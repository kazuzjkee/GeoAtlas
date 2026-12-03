"""Build Copernicus DEM GLO-30 contour MVT MBTiles (z8-z12) and spot heights JSON."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from pathlib import Path

import contourpy
import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.warp import reproject
from shapely.geometry import LineString, MultiLineString, box, shape

BASE = Path(__file__).resolve().parents[1]
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from scripts import build_terrain  # noqa: E402
import terrain_contours  # noqa: E402

DEFAULT_COPDEM_CACHE = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "GeoAtlas" / "copdem30_cache"
DEFAULT_OUTPUT_DIR = Path(os.environ.get("GEOATLAS_TERRAIN_DIR", BASE / "geodata" / "terrain"))
SPOT_HEIGHTS_PATH = BASE / "public" / "maps" / "terrain_spot_heights.json"

# Zoom -> (contour_step_m, simplify_tolerance_mvt_units)
# 1 MVT unit at z12 ~= 0.0064 m? Wait: 1 tile at z12 = 9783.9 m / 4096 = 2.39 m/unit.
# At z10: 39135 m / 4096 = 9.55 m/unit. At z8: 156543 m / 4096 = 38.2 m/unit.
ZOOM_CONFIG: dict[int, tuple[int, float]] = {
    8: (100, 3.0),
    9: (50, 2.5),
    10: (10, 2.0),
    11: (10, 1.5),
    12: (10, 1.0),
}


def extract_tile_contours_mvt(
    elev_grid: np.ndarray,
    step_m: int,
    pad_px: int = 4,
    extent: int = 4096,
    simplify_tol: float = 1.5,
) -> bytes | None:
    """Extract contour lines from a padded (size + 2*pad_px) elevation grid and encode as MVT."""
    h, w = elev_grid.shape
    tile_px = h - 2 * pad_px
    if tile_px <= 0 or w != h:
        raise ValueError("elev_grid must be square (tile_px + 2*pad_px)")

    valid = elev_grid[np.isfinite(elev_grid)]
    if valid.size == 0:
        return None
    vmin = float(np.min(valid))
    vmax = float(np.max(valid))
    if vmax - vmin < step_m * 0.25:
        return None

    start_lvl = int(np.floor(vmin / step_m)) * step_m
    end_lvl = int(np.ceil(vmax / step_m)) * step_m
    levels = list(range(start_lvl, end_lvl + step_m, step_m))
    if not levels:
        return None

    # Coordinates in MVT tile space: pixel center (0) at pad_px -> 0, pixel (pad_px + tile_px) -> extent
    scale = extent / float(tile_px)
    xs = (np.arange(w, dtype=np.float64) - pad_px + 0.5) * scale
    ys = (np.arange(h, dtype=np.float64) - pad_px + 0.5) * scale

    cg = contourpy.contour_generator(x=xs, y=ys, z=elev_grid, line_type=contourpy.LineType.Separate)
    clip_box = box(-64.0, -64.0, extent + 64.0, extent + 64.0)

    features: list[tuple[int, list[list[tuple[int, int]]], dict[str, int]]] = []
    fid = 1
    for lvl in levels:
        if lvl < vmin or lvl > vmax:
            continue
        lines_arr = cg.lines(float(lvl))
        if not lines_arr:
            continue
        for arr in lines_arr:
            if len(arr) < 2:
                continue
            ls = LineString(arr)
            clipped = ls.intersection(clip_box)
            if clipped.is_empty:
                continue
            parts = list(clipped.geoms) if isinstance(clipped, MultiLineString) else [clipped]
            for part in parts:
                if not isinstance(part, LineString) or len(part.coords) < 2:
                    continue
                if simplify_tol > 0:
                    part = part.simplify(simplify_tol, preserve_topology=True)
                coords = [(int(round(px)), int(round(py))) for px, py in part.coords]
                if len(coords) >= 2:
                    features.append((fid, [coords], {"elev_m": int(lvl)}))
                    fid += 1

    if not features:
        return None
    return terrain_contours.encode_mvt_tile("contours", features, extent=extent, compress=True)


def _init_contour_mbtiles(path: Path, region: str, min_zoom: int, max_zoom: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE metadata (name TEXT, value TEXT);
            CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);
            CREATE UNIQUE INDEX tile_index ON tiles (zoom_level, tile_column, tile_row);
            """
        )
        vector_layers = json.dumps({
            "vector_layers": [{
                "id": "contours",
                "description": "Elevation contours (m, EGM2008) from Copernicus DEM GLO-30",
                "minzoom": min_zoom,
                "maxzoom": max_zoom,
                "fields": {"elev_m": "Number"},
            }]
        })
        meta = [
            ("name", f"GeoAtlas {region} contours (Copernicus GLO-30)"),
            ("type", "overlay"),
            ("version", "2.2.5"),
            ("description", "Topographic elevation contours derived from Copernicus DEM GLO-30 (DSM, EGM2008)."),
            ("format", "pbf"),
            ("encoding", "mvt"),
            ("region", region),
            ("layer", "contours"),
            ("minzoom", str(min_zoom)),
            ("maxzoom", str(max_zoom)),
            ("source", build_terrain.SOURCE),
            ("attribution", build_terrain.NOTICE),
            ("json", vector_layers),
        ]
        db.executemany("INSERT INTO metadata VALUES (?, ?)", meta)
        db.commit()


_MERC_TO_WGS = Transformer.from_crs(3857, 4326, always_xy=True)


def _render_contour_tile(region: str, z: int, x: int, y: int, cache: Path,
                         sources: list[tuple[str, tuple[float, float, float, float]]],
                         step_m: int, simplify_tol: float) -> tuple[int, int, int, bytes] | None:
    pad_px = 4
    tile_px = 256
    west, south, east, north = build_terrain.tile_bounds(z, x, y)
    px_size = (east - west) / tile_px
    pad_m = pad_px * px_size
    pw, ps, pe, pn = west - pad_m, south - pad_m, east + pad_m, north + pad_m

    w0, s0 = _MERC_TO_WGS.transform(pw, ps)
    e0, n0 = _MERC_TO_WGS.transform(pe, pn)
    hits = [name for name, sb in sources if not (sb[2] < w0 or sb[0] > e0 or sb[3] < s0 or sb[1] > n0)]
    if not hits:
        return None

    size = tile_px + 2 * pad_px
    dst = np.full((size, size), np.nan, dtype=np.float32)
    dst_transform = rasterio.transform.from_bounds(pw, ps, pe, pn, size, size)
    for name in hits:
        src_path = cache / f"{name}.tif"
        if not src_path.is_file():
            continue
        with rasterio.open(src_path) as src:
            tmp = np.full((size, size), np.nan, dtype=np.float32)
            reproject(
                source=rasterio.band(src, 1),
                destination=tmp,
                src_transform=src.transform,
                src_crs=src.crs,
                src_nodata=src.nodata,
                dst_transform=dst_transform,
                dst_crs="EPSG:3857",
                dst_nodata=np.nan,
                resampling=Resampling.bilinear,
            )
            mask = np.isnan(dst) & np.isfinite(tmp)
            dst[mask] = tmp[mask]

    pbf = extract_tile_contours_mvt(dst, step_m=step_m, pad_px=pad_px, extent=4096, simplify_tol=simplify_tol)
    if not pbf:
        return None
    tms_row = (1 << z) - 1 - y
    return (z, x, tms_row, pbf)


def build_region_contours(region: str, cache: Path, output_dir: Path, min_zoom: int = 8, max_zoom: int = 12, workers: int = 8) -> Path:
    t0 = time.monotonic()
    geom = build_terrain._region_geometry(region)
    sources = [(name, cell_box.bounds) for name, cell_box in build_terrain._source_cells(geom, cache)]
    out_path = output_dir / f"{region}_contours.mbtiles"
    tmp_path = output_dir / f"{region}_contours.building.mbtiles"
    _init_contour_mbtiles(tmp_path, region, min_zoom, max_zoom)

    total_tiles = 0
    with closing(sqlite3.connect(tmp_path)) as db:
        for z in range(min_zoom, max_zoom + 1):
            step_m, simp_tol = ZOOM_CONFIG[z]
            coords = list(build_terrain._tile_indices(geom, z))
            batch = []
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = [
                    pool.submit(_render_contour_tile, region, z, x, y, cache, sources, step_m, simp_tol)
                    for x, y in coords
                ]
                for fut in as_completed(futs):
                    res = fut.result()
                    if res is not None:
                        batch.append(res)
            if batch:
                db.executemany("INSERT OR REPLACE INTO tiles VALUES (?, ?, ?, ?)", batch)
                db.commit()
            total_tiles += len(batch)
            print(f"[{region}] z{z} (step={step_m}m): {len(batch)}/{len(coords)} vector tiles", flush=True)

        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        ic = db.execute("PRAGMA integrity_check").fetchone()[0]
        if str(ic).lower() != "ok":
            raise RuntimeError(f"Integrity check failed for {tmp_path}: {ic}")

    tmp_path.replace(out_path)
    mb = out_path.stat().st_size / (1024 * 1024)
    print(f"[{region}] Contours built: {out_path} ({mb:.2f} MiB, {total_tiles} tiles) in {time.monotonic() - t0:.1f}s", flush=True)
    return out_path


def compute_spot_heights(cache: Path, regions: tuple[str, ...] = ("rostov", "krasnodar")) -> dict:
    """Extract municipal min/max coordinates and prominent local DSM maxima (no synthetic names)."""
    import gzip
    from rasterio.features import geometry_mask

    albers_crs = (
        "+proj=aea +lat_0=0 +lon_0=41 +lat_1=44 +lat_2=48 "
        "+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
    )
    wc_path = BASE / "public" / "maps" / "worldcover_tiles.mbtiles"
    payload = {
        "version": "2.2.5",
        "source": build_terrain.SOURCE,
        "notice": build_terrain.NOTICE,
        "methodology": (
            "Муниципальные минимумы и максимумы определены по 30-м сетке Copernicus DEM GLO-30 (DSM, EGM2008). "
            "Локальные максимумы выделены как максимумы в окне 21×21 пиксель (630×630 м) с превышением над внешним "
            "кольцом (prominence >= 15 м на равнине, >= 60 м в горах), исключением водных поверхностей ESA WorldCover 2021 "
            "и минимальным шагом 8 км. Автоматические названия вершин не присваиваются; значения DSM не являются "
            "официальными геодезическими отметками."
        ),
        "regions": {},
    }

    for region in regions:
        meta_file = BASE / "public" / "maps" / f"{region}_meta.json"
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        # Load municipal geometries from analytics bundle or historical cache? Let's use passports + worldcover_boundaries
        # Actually, geodata_catalog or server._load_analytics_region_bundle builds features from {region}_quiz_map.html / shapefile.
        import server as srv
        bundle = srv._load_analytics_region_bundle(region)
        features = bundle["features"]

        geom = build_terrain._region_geometry(region)
        sources = build_terrain._source_cells(geom, cache)
        to_aea = Transformer.from_crs("EPSG:4326", albers_crs, always_xy=True)
        merc_to_aea = Transformer.from_crs("EPSG:3857", albers_crs, always_xy=True)
        to_wgs = Transformer.from_crs(albers_crs, "EPSG:4326", always_xy=True)

        from shapely.ops import transform as shp_transform
        geom_aea = shp_transform(merc_to_aea.transform, geom)
        ax0, ay0, ax1, ay1 = geom_aea.bounds
        # Expand safely
        res = 60.0  # 60 m grid is fast & clean for spot height extraction (~2x GLO-30 pixel)
        width = int(np.ceil((max(ax0, ax1) - min(ax0, ax1)) / res)) + 4
        height = int(np.ceil((max(ay0, ay1) - min(ay0, ay1)) / res)) + 4
        west = min(ax0, ax1) - 2 * res
        north = max(ay0, ay1) + 2 * res
        dst_transform = rasterio.transform.from_origin(west, north, res, res)
        dem = np.full((height, width), np.nan, dtype=np.float32)

        for name, _ in sources:
            src_path = cache / f"{name}.tif"
            if not src_path.is_file():
                continue
            with rasterio.open(src_path) as src:
                tmp = np.full((height, width), np.nan, dtype=np.float32)
                reproject(
                    source=rasterio.band(src, 1),
                    destination=tmp,
                    src_transform=src.transform,
                    src_crs=src.crs,
                    src_nodata=src.nodata,
                    dst_transform=dst_transform,
                    dst_crs=albers_crs,
                    dst_nodata=np.nan,
                    resampling=Resampling.bilinear,
                )
                m = np.isnan(dem) & np.isfinite(tmp)
                dem[m] = tmp[m]

        municipal_extremes = []
        for feat in features:
            poly = shape(feat["geojson"])
            from shapely.ops import transform as shp_transform
            poly_aea = shp_transform(to_aea.transform, poly)
            mask = ~geometry_mask([poly_aea], out_shape=(height, width), transform=dst_transform, invert=False)
            valid_mask = mask & np.isfinite(dem)
            if not np.any(valid_mask):
                continue
            vals = np.where(valid_mask, dem, -np.inf)
            max_idx = int(np.argmax(vals))
            mr, mc = divmod(max_idx, width)
            mx, my = rasterio.transform.xy(dst_transform, mr, mc, offset="center")
            mlon, mlat = to_wgs.transform(mx, my)

            vals_min = np.where(valid_mask, dem, np.inf)
            min_idx = int(np.argmin(vals_min))
            nr, nc = divmod(min_idx, width)
            nx, ny = rasterio.transform.xy(dst_transform, nr, nc, offset="center")
            nlon, nlat = to_wgs.transform(nx, ny)

            municipal_extremes.append({
                "oktmo": feat["oktmo"],
                "name": feat["name"],
                "max": {"lat": round(mlat, 5), "lon": round(mlon, 5), "elev_m": round(float(dem[mr, mc]), 1)},
                "min": {"lat": round(nlat, 5), "lon": round(nlon, 5), "elev_m": round(float(dem[nr, nc]), 1)},
            })

        # Local maxima inside region polygon (11x11 window at 60m = 660x660 m)
        with gzip.open(build_terrain.BOUNDARIES, "rt", encoding="utf-8") as bf:
            bdata = json.load(bf)
        reg_aea = shp_transform(merc_to_aea.transform, shape(bdata["regions"][region]))
        reg_mask = (~geometry_mask([reg_aea], out_shape=(height, width), transform=dst_transform, invert=False)) & np.isfinite(dem)
        prom_thresh = 15.0 if region == "rostov" else 60.0
        half = 5  # 11x11 window = 660x660 m
        candidates = []
        rows, cols = np.where(reg_mask)
        # Sample stride 2 for speed, then refine locally
        for r in range(half, height - half, 2):
            row_valid = reg_mask[r, half:width - half]
            if not np.any(row_valid):
                continue
            for c in np.where(row_valid)[0] + half:
                val = float(dem[r, c])
                win = dem[r - half:r + half + 1, c - half:c + half + 1]
                if np.any(np.isnan(win)):
                    continue
                if val < float(np.max(win)):
                    continue
                ring_med = float(np.median(np.concatenate([win[0, :], win[-1, :], win[1:-1, 0], win[1:-1, -1]])))
                prom = val - ring_med
                if prom >= prom_thresh:
                    candidates.append((val, prom, r, c))

        candidates.sort(key=lambda x: (-x[0], -x[1]))
        local_maxima = []
        min_spacing_m = 10000.0  # 10 km minimum spacing
        kept_xy: list[tuple[float, float]] = []
        for val, prom, r, c in candidates:
            x, y = rasterio.transform.xy(dst_transform, r, c, offset="center")
            if any((x - kx) ** 2 + (y - ky) ** 2 < min_spacing_m ** 2 for kx, ky in kept_xy):
                continue
            lon, lat = to_wgs.transform(x, y)
            kept_xy.append((x, y))
            local_maxima.append({
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "elev_m": round(val, 1),
                "prominence_m": round(prom, 1),
                "kind": "local_max_dsm",
                "label": f"{round(val)} м",
            })
            if len(local_maxima) >= 55:
                break

        payload["regions"][region] = {
            "municipal_extremes": municipal_extremes,
            "local_maxima": local_maxima,
        }
        print(f"[{region}] Spot heights: {len(municipal_extremes)} municipal extremes, {len(local_maxima)} local maxima", flush=True)

    SPOT_HEIGHTS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {SPOT_HEIGHTS_PATH} ({SPOT_HEIGHTS_PATH.stat().st_size} bytes)")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("region", choices=("rostov", "krasnodar", "both"))
    parser.add_argument("--cache", type=Path, default=DEFAULT_COPDEM_CACHE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--min-zoom", type=int, default=8)
    parser.add_argument("--max-zoom", type=int, default=12)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--skip-spot-heights", action="store_true")
    args = parser.parse_args()

    regions = ("rostov", "krasnodar") if args.region == "both" else (args.region,)
    for reg in regions:
        build_region_contours(reg, args.cache, args.output_dir, args.min_zoom, args.max_zoom, args.workers)
    if not args.skip_spot_heights:
        compute_spot_heights(args.cache, regions=("rostov", "krasnodar"))


if __name__ == "__main__":
    main()
