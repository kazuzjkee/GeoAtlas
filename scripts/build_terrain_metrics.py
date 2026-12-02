"""Build morphometric MBTiles (slope, aspect, TRI, local relief) and zonal statistics
for all 99 municipalities from cached Copernicus DEM GLO-30 COG rasters.

Methodology:
- Reprojects seamless Copernicus GLO-30 mosaic into Albers Equal Area Conic (30 m x 30 m metric grid).
- Computes Horn (1981) slope/aspect, Riley (1999) TRI, 5x5 local relief, and TPI in metres.
- Excludes ESA WorldCover 2021 permanent water (class 80) from slope/aspect/TRI zonal stats.
- Never fabricates missing values or treats NoData as zero.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import CRS, Transformer
import rasterio
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.merge import merge
from rasterio.transform import from_bounds
from rasterio.warp import reproject
from shapely.geometry import shape
from shapely.ops import transform as shp_transform

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

import terrain_metrics  # noqa: E402
import worldcover  # noqa: E402

AEA_CRS = CRS.from_proj4(
    "+proj=aea +lat_1=44 +lat_2=48 +lat_0=46 +lon_0=40 +datum=WGS84 +units=m +no_defs"
)
GRID_RES_M = 30.0
HALF = 20037508.342789244
BOUNDARIES_FILE = BASE_DIR / "public" / "maps" / "worldcover_boundaries.json.gz"
OUTPUT_STATS_FILE = BASE_DIR / "public" / "maps" / "terrain_municipal_stats.json"

DERIVED_LAYERS = ("slope", "aspect", "tri", "relief")


def default_cog_cache() -> Path:
    env_cache = os.environ.get("GEOATLAS_COPDEM_CACHE", "").strip()
    if env_cache:
        return Path(env_cache)
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        cand = Path(local_app) / "GeoAtlas" / "copdem30_cache"
        if cand.is_dir():
            return cand
    return Path(os.environ.get("TEMP", "/tmp")) / "geoatlas_copdem30_cache"


def default_terrain_dir() -> Path:
    env_dir = os.environ.get("GEOATLAS_TERRAIN_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return BASE_DIR / "geodata" / "terrain"


def _encode_layer_uint8(layer: str, arr: np.ndarray) -> np.ndarray:
    """Encode float32 morphometric array into compact uint8 (0 = NoData)."""
    valid = np.isfinite(arr)
    out = np.zeros(arr.shape, dtype=np.uint8)
    if not np.any(valid):
        return out
    if layer == "slope":
        vals = np.clip(arr[valid], 0.0, 90.0)
        out[valid] = np.clip(np.rint(vals * (249.0 / 90.0)) + 1.0, 1, 250).astype(np.uint8)
    elif layer == "aspect":
        vals = arr[valid]
        flat_mask = vals < 0.0
        codes = np.where(
            flat_mask,
            1.0,
            np.clip(np.rint((vals % 360.0) * (253.0 / 360.0)) + 2.0, 2, 255),
        )
        out[valid] = codes.astype(np.uint8)
    elif layer == "tri":
        vals = np.clip(arr[valid], 0.0, 500.0)
        out[valid] = np.clip(np.rint(np.sqrt(vals / 500.0) * 249.0) + 1.0, 1, 250).astype(np.uint8)
    elif layer == "relief":
        vals = np.clip(arr[valid], 0.0, 1000.0)
        out[valid] = np.clip(np.rint(np.sqrt(vals / 1000.0) * 249.0) + 1.0, 1, 250).astype(np.uint8)
    else:
        raise ValueError(f"Unsupported layer: {layer}")
    return out


def _tile_bounds_3857(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    span = 2.0 * HALF / (1 << z)
    west = -HALF + x * span
    north = HALF - y * span
    return west, north - span, west + span, north


def _build_water_mask_aea(region: str, shape_hw: tuple[int, int], aea_transform) -> np.ndarray:
    """Rasterize ESA WorldCover 2021 permanent water (class 80) onto the 30 m AEA grid."""
    h, w = shape_hw
    if not worldcover.TILE_DB.is_file():
        return np.zeros((h, w), dtype=bool)

    with closing(sqlite3.connect(f"{worldcover.TILE_DB.as_uri()}?mode=ro", uri=True)) as conn:
        rows = conn.execute(
            "SELECT tile_column, tile_row, tile_data FROM tiles WHERE zoom_level = ?",
            (worldcover.MAX_ZOOM,),
        ).fetchall()
    if not rows:
        return np.zeros((h, w), dtype=bool)

    # Read regional WorldCover z11 tiles directly from the shared archive
    to_aea = Transformer.from_crs(AEA_CRS, CRS.from_epsg(3857), always_xy=True)
    minx, maxy = aea_transform.c, aea_transform.f
    maxx = minx + w * aea_transform.a
    miny = maxy + h * aea_transform.e
    xs, ys = to_aea.transform([minx, maxx, minx, maxx], [miny, miny, maxy, maxy])
    w3857_minx, w3857_maxx = min(xs), max(xs)
    w3857_miny, w3857_maxy = min(ys), max(ys)

    z = worldcover.MAX_ZOOM
    span = 2.0 * HALF / (1 << z)
    x0 = max(0, int(math.floor((w3857_minx + HALF) / span)))
    x1 = min((1 << z) - 1, int(math.floor((w3857_maxx + HALF) / span)))
    y0 = max(0, int(math.floor((HALF - w3857_maxy) / span)))
    y1 = min((1 << z) - 1, int(math.floor((HALF - w3857_miny) / span)))

    mosaic_w = (x1 - x0 + 1) * 256
    mosaic_h = (y1 - y0 + 1) * 256
    wc_mosaic = np.zeros((mosaic_h, mosaic_w), dtype=np.uint8)
    tile_map = {(int(c), (1 << z) - 1 - int(r)): data for c, r, data in rows}
    water_rgb = np.array([0, 100, 200], dtype=np.uint8)  # ESA WorldCover class 80 #0064c8

    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            blob = tile_map.get((tx, ty))
            if not blob:
                continue
            with Image.open(__import__("io").BytesIO(blob)) as im:
                rgba = np.asarray(im.convert("RGBA"))
            is_water = (
                (rgba[:, :, 3] > 0)
                & (rgba[:, :, 0] == water_rgb[0])
                & (rgba[:, :, 1] == water_rgb[1])
                & (rgba[:, :, 2] == water_rgb[2])
            ).astype(np.uint8)
            oy = (ty - y0) * 256
            ox = (tx - x0) * 256
            wc_mosaic[oy:oy + 256, ox:ox + 256] = is_water

    wc_west = -HALF + x0 * span
    wc_north = HALF - y0 * span
    wc_east = wc_west + (x1 - x0 + 1) * span
    wc_south = wc_north - (y1 - y0 + 1) * span
    wc_transform = from_bounds(wc_west, wc_south, wc_east, wc_north, mosaic_w, mosaic_h)

    water_aea = np.zeros((h, w), dtype=np.uint8)
    reproject(
        source=wc_mosaic,
        destination=water_aea,
        src_transform=wc_transform,
        src_crs=CRS.from_epsg(3857),
        dst_transform=aea_transform,
        dst_crs=AEA_CRS,
        resampling=Resampling.nearest,
    )
    return water_aea > 0


def _compute_zonal_stats(
    oktmo_grid: np.ndarray,
    munis: list[dict],
    dem: np.ndarray,
    slope: np.ndarray,
    aspect: np.ndarray,
    tri: np.ndarray,
    relief: np.ndarray,
    tpi: np.ndarray,
    water_mask: np.ndarray,
) -> tuple[dict[str, dict], dict]:
    """Compute exact pixel-area-weighted zonal statistics for all municipalities and the region."""

    def _summarize_mask(mask: np.ndarray) -> dict:
        total_px = int(np.count_nonzero(mask))
        dem_vals = dem[mask]
        valid_dem = np.isfinite(dem_vals)
        valid_dem_px = int(np.count_nonzero(valid_dem))
        cov_pct = round((valid_dem_px / total_px) * 100.0, 2) if total_px > 0 else 0.0

        d_clean = dem_vals[valid_dem]
        land_mask = mask & (~water_mask)
        water_excl_px = int(np.count_nonzero(mask & water_mask & np.isfinite(dem)))

        sl_vals = slope[land_mask]
        sl_clean = sl_vals[np.isfinite(sl_vals)]

        as_vals = aspect[land_mask]
        as_clean = as_vals[np.isfinite(as_vals)]

        tr_vals = tri[land_mask]
        tr_clean = tr_vals[np.isfinite(tr_vals)]

        rl_vals = relief[land_mask]
        rl_clean = rl_vals[np.isfinite(rl_vals)]

        tp_vals = tpi[land_mask]
        tp_clean = tp_vals[np.isfinite(tp_vals)]

        if d_clean.size == 0:
            return {
                "total_pixels": total_px,
                "valid_dem_pixels": 0,
                "water_excluded_pixels": water_excl_px,
                "dem_coverage_pct": 0.0,
            }

        elev_bins = {}
        for key, lo, hi, _ in terrain_metrics.ELEVATION_BINS:
            c = int(np.count_nonzero((d_clean >= lo) & (d_clean < hi)))
            elev_bins[key] = round((c / d_clean.size) * 100.0, 2)

        # Hypsometric curve: 11 quantile points (0%..100% area above elevation)
        pcts = [100, 90, 80, 70, 60, 50, 40, 30, 20, 10, 0]
        hyps_vals = np.percentile(d_clean, pcts)
        hyps_curve = [
            {"area_above_pct": 100 - p, "elevation_m": round(float(v), 1)}
            for p, v in zip(pcts, hyps_vals)
        ]

        slope_bins = {}
        if sl_clean.size > 0:
            for key, lo, hi in terrain_metrics.SLOPE_BINS:
                c = int(np.count_nonzero((sl_clean >= lo) & (sl_clean < hi)))
                slope_bins[key] = round((c / sl_clean.size) * 100.0, 2)

        aspect_bins = {}
        if as_clean.size > 0:
            flat_c = int(np.count_nonzero(as_clean < 0.0))
            aspect_bins["flat"] = round((flat_c / as_clean.size) * 100.0, 2)
            non_flat = as_clean[as_clean >= 0.0]
            for idx, lbl in enumerate(terrain_metrics.ASPECT_LABELS):
                if lbl == "N":
                    c = int(np.count_nonzero((non_flat >= 337.5) | (non_flat < 22.5)))
                else:
                    lo = idx * 45.0 - 22.5
                    hi = lo + 45.0
                    c = int(np.count_nonzero((non_flat >= lo) & (non_flat < hi)))
                aspect_bins[lbl] = round((c / as_clean.size) * 100.0, 2)

        emin = float(np.min(d_clean))
        emax = float(np.max(d_clean))
        return {
            "total_pixels": total_px,
            "valid_dem_pixels": valid_dem_px,
            "land_slope_pixels": int(sl_clean.size),
            "water_excluded_pixels": water_excl_px,
            "dem_coverage_pct": cov_pct,
            "elev_min_m": round(emin, 1),
            "elev_max_m": round(emax, 1),
            "elev_range_m": round(emax - emin, 1),
            "elev_mean_m": round(float(np.mean(d_clean)), 1),
            "elev_median_m": round(float(np.median(d_clean)), 1),
            "elev_p10_m": round(float(np.percentile(d_clean, 10)), 1),
            "elev_p90_m": round(float(np.percentile(d_clean, 90)), 1),
            "slope_mean_deg": round(float(np.mean(sl_clean)), 2) if sl_clean.size > 0 else None,
            "slope_median_deg": round(float(np.median(sl_clean)), 2) if sl_clean.size > 0 else None,
            "slope_bins_pct": slope_bins,
            "aspect_bins_pct": aspect_bins,
            "elevation_bins_pct": elev_bins,
            "hypsometric_curve": hyps_curve,
            "tri_mean_m": round(float(np.mean(tr_clean)), 2) if tr_clean.size > 0 else None,
            "relief_mean_m": round(float(np.mean(rl_clean)), 2) if rl_clean.size > 0 else None,
            "tpi_mean_m": round(float(np.mean(tp_clean)), 2) if tp_clean.size > 0 else None,
        }

    muni_stats: dict[str, dict] = {}
    for idx, feat in enumerate(munis, start=1):
        ok = feat["oktmo"]
        m_mask = oktmo_grid == idx
        st = _summarize_mask(m_mask)
        st["oktmo"] = ok
        st["name"] = feat["name"]
        muni_stats[ok] = st

    reg_mask = oktmo_grid > 0
    region_summary = _summarize_mask(reg_mask)
    return muni_stats, region_summary


def _write_derived_mbtiles(
    region: str,
    layer: str,
    src_uint8: np.ndarray,
    aea_transform,
    reg_geom_3857,
    out_dir: Path,
    min_zoom: int = 6,
    max_zoom: int = 10,
) -> dict:
    """Reproject metric uint8 morphometric grid into EPSG:3857 MBTiles (z6..z10)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{region}_{layer}.mbtiles"
    tmp_path = out_dir / f"{region}_{layer}.building.mbtiles"
    if tmp_path.exists():
        tmp_path.unlink()

    resampling_mode = Resampling.nearest
    tile_count = 0

    with closing(sqlite3.connect(tmp_path)) as db:
        db.execute("CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT)")
        db.execute(
            "CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB, "
            "PRIMARY KEY (zoom_level, tile_column, tile_row))"
        )
        r_minx, r_miny, r_maxx, r_maxy = reg_geom_3857.bounds
        for z in range(min_zoom, max_zoom + 1):
            span = 2.0 * HALF / (1 << z)
            x0 = max(0, int(math.floor((r_minx + HALF) / span)))
            x1 = min((1 << z) - 1, int(math.floor((r_maxx + HALF) / span)))
            y0 = max(0, int(math.floor((HALF - r_maxy) / span)))
            y1 = min((1 << z) - 1, int(math.floor((HALF - r_miny) / span)))
            for ty in range(y0, y1 + 1):
                for tx in range(x0, x1 + 1):
                    w, s, e, n = _tile_bounds_3857(z, tx, ty)
                    tile_arr = np.zeros((256, 256), dtype=np.uint8)
                    reproject(
                        source=src_uint8,
                        destination=tile_arr,
                        src_transform=aea_transform,
                        src_crs=AEA_CRS,
                        dst_transform=from_bounds(w, s, e, n, 256, 256),
                        dst_crs=CRS.from_epsg(3857),
                        src_nodata=0,
                        dst_nodata=0,
                        resampling=resampling_mode,
                    )
                    if not np.any(tile_arr > 0):
                        continue
                    buf = __import__("io").BytesIO()
                    Image.fromarray(tile_arr, mode="L").save(buf, format="PNG", optimize=True)
                    tms_row = (1 << z) - 1 - ty
                    db.execute(
                        "INSERT INTO tiles VALUES (?, ?, ?, ?)",
                        (z, tx, tms_row, buf.getvalue()),
                    )
                    tile_count += 1
            print(f"{region}_{layer}: z={z}, cumulative tiles={tile_count}", flush=True)

        db.executemany(
            "INSERT INTO metadata VALUES (?, ?)",
            [
                ("name", f"GeoAtlas {region} {layer}"),
                ("region", region),
                ("layer", layer),
                ("encoding", "quantized_uint8"),
                ("format", "png"),
                ("minzoom", str(min_zoom)),
                ("maxzoom", str(max_zoom)),
                ("source", "Copernicus DEM GLO-30 Public (2021, DSM, EGM2008)"),
                ("resampling", "Albers Equal Area 30m -> WebMercator nearest"),
            ],
        )
        db.commit()
        ic = db.execute("PRAGMA integrity_check").fetchone()[0]
        if str(ic).lower() != "ok":
            raise RuntimeError(f"Integrity check failed for {tmp_path}: {ic}")

    tmp_path.replace(out_path)
    return {
        "region": region,
        "layer": layer,
        "filename": out_path.name,
        "size_bytes": out_path.stat().st_size,
        "tiles": tile_count,
        "minzoom": min_zoom,
        "maxzoom": max_zoom,
    }


def process_region(region: str, cog_cache: Path, terrain_dir: Path, max_zoom: int = 10) -> tuple[dict, dict, list[dict]]:
    import server

    with gzip.open(BOUNDARIES_FILE, "rt", encoding="utf-8") as f:
        bdata = json.load(f)
    reg_geom_3857 = shape(bdata["regions"][region]).buffer(10000.0)
    to_aea = Transformer.from_crs(CRS.from_epsg(3857), AEA_CRS, always_xy=True).transform
    to_4326 = Transformer.from_crs(CRS.from_epsg(3857), CRS.from_epsg(4326), always_xy=True).transform
    reg_geom_aea = shp_transform(to_aea, reg_geom_3857)
    reg_geom_4326 = shp_transform(to_4326, reg_geom_3857)

    minx, miny, maxx, maxy = reg_geom_aea.bounds
    width = int(math.ceil((maxx - minx) / GRID_RES_M))
    height = int(math.ceil((maxy - miny) / GRID_RES_M))
    aea_transform = from_bounds(minx, miny, minx + width * GRID_RES_M, miny + height * GRID_RES_M, width, height)

    # Select intersecting cached COG files
    cog_files = sorted(cog_cache.glob("*.tif"))
    if not cog_files:
        raise FileNotFoundError(f"No Copernicus COG .tif files found in {cog_cache}")
    b4326 = reg_geom_4326.bounds
    intersecting = []
    for cf in cog_files:
        with rasterio.open(cf) as src:
            sb = src.bounds
            if not (sb.right < b4326[0] or sb.left > b4326[2] or sb.top < b4326[1] or sb.bottom > b4326[3]):
                intersecting.append(cf)
    print(f"{region}: reprojecting {len(intersecting)} COG tiles into {width}x{height} Albers 30m grid...", flush=True)

    # Mosaic in 4326 across buffered extent (only ~10-20 tiles) and warp seamlessly into 30m AEA
    srcs = [rasterio.open(p) for p in intersecting]
    try:
        mosaic_4326, mosaic_tf = merge(srcs, bounds=b4326, nodata=np.nan)
        dem_aea = np.full((height, width), np.nan, dtype=np.float32)
        reproject(
            source=mosaic_4326[0],
            destination=dem_aea,
            src_transform=mosaic_tf,
            src_crs=CRS.from_epsg(4326),
            dst_transform=aea_transform,
            dst_crs=AEA_CRS,
            src_nodata=np.nan,
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )
    finally:
        for s in srcs:
            s.close()

    # Compute morphometry in overlapping horizontal strips to bound RAM usage cleanly
    slope = np.full((height, width), np.nan, dtype=np.float32)
    aspect = np.full((height, width), np.nan, dtype=np.float32)
    tri = np.full((height, width), np.nan, dtype=np.float32)
    relief = np.full((height, width), np.nan, dtype=np.float32)
    tpi = np.full((height, width), np.nan, dtype=np.float32)

    strip_h = 1024
    ov = 4
    for y0 in range(0, height, strip_h):
        y1 = min(height, y0 + strip_h)
        sy0 = max(0, y0 - ov)
        sy1 = min(height, y1 + ov)
        res = terrain_metrics.compute_morphometry(dem_aea[sy0:sy1, :], GRID_RES_M, GRID_RES_M)
        top_cut = y0 - sy0
        bot_cut = top_cut + (y1 - y0)
        slope[y0:y1, :] = res["slope"][top_cut:bot_cut, :]
        aspect[y0:y1, :] = res["aspect"][top_cut:bot_cut, :]
        tri[y0:y1, :] = res["tri"][top_cut:bot_cut, :]
        relief[y0:y1, :] = res["relief"][top_cut:bot_cut, :]
        tpi[y0:y1, :] = res["tpi"][top_cut:bot_cut, :]

    # Rasterize all municipalities (55 / 44) onto the exact 30m AEA grid
    bundle = server._load_analytics_region_bundle(region)
    munis = bundle["features"]
    to_aea_4326 = Transformer.from_crs(CRS.from_epsg(4326), AEA_CRS, always_xy=True).transform
    shapes = []
    for idx, feat in enumerate(munis, start=1):
        geom_aea = shp_transform(to_aea_4326, shape(feat["geojson"]))
        shapes.append((geom_aea, idx))
    oktmo_grid = rasterize(shapes, out_shape=(height, width), transform=aea_transform, fill=0, dtype="int32")

    water_mask = _build_water_mask_aea(region, (height, width), aea_transform)
    muni_stats, reg_summary = _compute_zonal_stats(
        oktmo_grid, munis, dem_aea, slope, aspect, tri, relief, tpi, water_mask
    )

    # Generate compact derived MBTiles (z6..z10)
    layer_arrays = {"slope": slope, "aspect": aspect, "tri": tri, "relief": relief}
    built_layers = []
    for lyr in DERIVED_LAYERS:
        q = _encode_layer_uint8(lyr, layer_arrays[lyr])
        info = _write_derived_mbtiles(
            region, lyr, q, aea_transform, shape(bdata["regions"][region]).buffer(10000.0),
            terrain_dir, min_zoom=6, max_zoom=max_zoom,
        )
        built_layers.append(info)

    return muni_stats, reg_summary, built_layers


def main() -> int:
    parser = argparse.ArgumentParser(description="Build GeoAtlas morphometric MBTiles and 99-municipality terrain stats.")
    parser.add_argument("region", nargs="?", default="both", choices=("rostov", "krasnodar", "both"))
    parser.add_argument("--cache", type=Path, default=default_cog_cache())
    parser.add_argument("--terrain-dir", type=Path, default=default_terrain_dir())
    parser.add_argument("--max-zoom", type=int, default=10)
    args = parser.parse_args()

    regions = ("rostov", "krasnodar") if args.region == "both" else (args.region,)
    all_stats = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "methodology": {
            "dem_source": "Copernicus DEM GLO-30 Public (2021, DSM, EGM2008)",
            "grid_projection": "Albers Equal Area Conic (30 m x 30 m)",
            "slope_aspect_algorithm": "Horn (1981) 3x3 weighted gradient; flat threshold < 1.0 deg",
            "tri_algorithm": "Riley et al. (1999) 3x3 sqrt(sum((z_i - z_0)^2))",
            "local_relief_algorithm": "5x5 window (150x150 m) max - min",
            "water_exclusion": "ESA WorldCover 2021 permanent water (class 80) excluded from slope/aspect/TRI zonal metrics",
            "nodata_policy": "NoData pixels preserved as null/NaN and excluded from denominators",
        },
        "regions": {},
        "derived_layers": [],
    }

    for rk in regions:
        m_stats, r_sum, layers = process_region(rk, args.cache, args.terrain_dir, max_zoom=args.max_zoom)
        all_stats["regions"][rk] = {
            "region_summary": r_sum,
            "municipalities": m_stats,
        }
        all_stats["derived_layers"].extend(layers)

    OUTPUT_STATS_FILE.write_text(json.dumps(all_stats, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {OUTPUT_STATS_FILE} ({OUTPUT_STATS_FILE.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
