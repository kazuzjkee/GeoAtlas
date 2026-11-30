"""
GeoAtlas — Regional ESA WorldCover 10m Raster Tile Builder (MBTiles).

Clips cached ESA WorldCover 2020 (v100) & 2021 (v200) 10m COG GeoTIFFs to
Rostov Oblast & Krasnodar Krai boundaries, reprojects with nearest-neighbor
resampling (preserving exact discrete ESA class codes), and writes indexed
paletted PNG tiles (z=6..11) to public/maps/worldcover_tiles.mbtiles.
Also exports the individual projected boundaries for runtime tile masking.

License: CC BY 4.0 (ESA WorldCover).
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import sqlite3
import struct
import tempfile
import zlib
from pathlib import Path
from typing import Dict, List, Tuple

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds
from rasterio.warp import reproject
from shapely.geometry import box, mapping
from shapely.ops import unary_union

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_MBTILES = BASE_DIR / "public" / "maps" / "worldcover_tiles.mbtiles"
OUT_BOUNDARIES = OUT_MBTILES.with_name("worldcover_boundaries.json.gz")
CACHE_DIR = Path(tempfile.gettempdir()) / "geoatlas_esa_worldcover_cache"

ROSTOV_SHP = BASE_DIR / "Py_Geo" / "shape" / "rostov" / "raion.shp"
KRASNODAR_SHP = BASE_DIR / "Py_Geo" / "shape" / "krasnodar" / "boundary-3857.shp"

# Fixed palette order: index 0 = transparent NoData, indices 1..11 = 11 ESA classes
ESA_CLASSES_ORDERED: List[Tuple[int, str, Tuple[int, int, int]]] = [
    (10, "Деревья", (0, 100, 0)),
    (20, "Кустарниковая растительность", (255, 187, 34)),
    (30, "Травянистая растительность", (255, 255, 76)),
    (40, "Сельскохозяйственные земли", (240, 150, 255)),
    (50, "Застроенные территории", (250, 0, 0)),
    (60, "Голые и малорастительные поверхности", (180, 180, 180)),
    (70, "Снег и лёд", (240, 240, 240)),
    (80, "Постоянные водоёмы", (0, 100, 200)),
    (90, "Травянистые заболоченные территории", (0, 150, 160)),
    (95, "Мангровая растительность", (0, 207, 117)),
    (100, "Мхи и лишайники", (250, 230, 160)),
]

CLASS_TO_PALETTE_IDX: Dict[int, int] = {code: idx + 1 for idx, (code, _, _) in enumerate(ESA_CLASSES_ORDERED)}
PALETTE_IDX_TO_CLASS: Dict[int, int] = {idx + 1: code for idx, (code, _, _) in enumerate(ESA_CLASSES_ORDERED)}

WEBMERCATOR_HALF = 20037508.342789244


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    body = chunk_type + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def encode_indexed_png(idx_arr: np.ndarray) -> bytes:
    """Encodes a 256x256 uint8 palette-index array into a compact indexed PNG with tRNS."""
    h, w = idx_arr.shape
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0)
    plte_bytes = bytearray([0, 0, 0])
    for _, _, rgb in ESA_CLASSES_ORDERED:
        plte_bytes.extend(rgb)
    trns_bytes = bytes([0] + [255] * len(ESA_CLASSES_ORDERED))

    # Prepend filter byte 0 to every scanline
    raw = np.zeros((h, w + 1), dtype=np.uint8)
    raw[:, 1:] = idx_arr
    idat = zlib.compress(raw.tobytes(), level=6)

    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"PLTE", bytes(plte_bytes))
        + _png_chunk(b"tRNS", trns_bytes)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def _tile_bounds_3857(z: int, x: int, y: int) -> Tuple[float, float, float, float]:
    n = 2 ** z
    tile_span = (2 * WEBMERCATOR_HALF) / n
    minx = -WEBMERCATOR_HALF + x * tile_span
    maxx = minx + tile_span
    maxy = WEBMERCATOR_HALF - y * tile_span
    miny = maxy - tile_span
    return minx, miny, maxx, maxy


def _lonlat_to_tile(lon: float, lat: float, z: int) -> Tuple[int, int]:
    lat_rad = math.radians(lat)
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def load_regions_3857():
    return {
        region: unary_union(gpd.read_file(path).to_crs("EPSG:3857").geometry.buffer(0))
        for region, path in (("rostov", ROSTOV_SHP), ("krasnodar", KRASNODAR_SHP))
    }


def write_boundaries(regions) -> None:
    data = {"crs": "EPSG:3857", "regions": {key: mapping(geom) for key, geom in regions.items()}}
    payload = json.dumps(data, separators=(",", ":")).encode("utf-8")
    OUT_BOUNDARIES.write_bytes(gzip.compress(payload, mtime=0))


def build_mbtiles(zoom_min: int = 6, zoom_max: int = 11) -> Path:
    if not CACHE_DIR.exists():
        raise FileNotFoundError(f"ESA WorldCover cache not found at {CACHE_DIR}. Run scripts/build_land_cover.py first.")

    regions = load_regions_3857()
    full_3857 = unary_union(list(regions.values()))
    full_4326 = gpd.GeoSeries([full_3857], crs="EPSG:3857").to_crs("EPSG:4326").iloc[0]
    min_lon, min_lat, max_lon, max_lat = full_4326.bounds

    # Vectorized LUT mapping ESA raw codes (0..255) -> palette index (0..11)
    lut = np.zeros(256, dtype=np.uint8)
    for code, idx in CLASS_TO_PALETTE_IDX.items():
        lut[code] = idx

    OUT_MBTILES.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = OUT_MBTILES.with_suffix(".tmp.mbtiles")
    if tmp_db.exists():
        tmp_db.unlink()

    conn = sqlite3.connect(tmp_db)
    cur = conn.cursor()
    cur.execute("CREATE TABLE metadata (name TEXT PRIMARY KEY, value TEXT)")
    cur.execute(
        "CREATE TABLE tiles (year TEXT NOT NULL, zoom_level INTEGER NOT NULL, tile_column INTEGER NOT NULL, tile_row INTEGER NOT NULL, tile_data BLOB NOT NULL, PRIMARY KEY (year, zoom_level, tile_column, tile_row))"
    )

    meta_items = {
        "name": "ESA WorldCover 10m (Rostov Oblast & Krasnodar Krai)",
        "format": "png",
        "license": "CC BY 4.0",
        "attribution": "© ESA WorldCover project 2020 / 2021 (CC BY 4.0)",
        "products": json.dumps({"2020": "WorldCover 10m 2020 v100", "2021": "WorldCover 10m 2021 v200"}, ensure_ascii=False),
        "bounds": f"{min_lon:.5f},{min_lat:.5f},{max_lon:.5f},{max_lat:.5f}",
        "minzoom": str(zoom_min),
        "maxzoom": str(zoom_max),
        "classes": json.dumps([{"code": c, "name": n, "rgb": rgb} for c, n, rgb in ESA_CLASSES_ORDERED], ensure_ascii=False),
    }
    cur.executemany("INSERT INTO metadata (name, value) VALUES (?, ?)", list(meta_items.items()))

    total_tiles = 0
    for year in ("2020", "2021"):
        tif_paths = sorted(CACHE_DIR.glob(f"ESA_WorldCover_10m_{year}_*.tif"))
        if not tif_paths:
            raise FileNotFoundError(f"No cached COG tiles found for {year} in {CACHE_DIR}")

        # Validate CRS of every cached source file
        srcs = []
        for p in tif_paths:
            src = rasterio.open(p)
            if str(src.crs) != "EPSG:4326":
                raise ValueError(f"Unexpected CRS {src.crs} in {p.name}")
            srcs.append((src, box(*src.bounds)))

        src_items = [
            (
                s,
                gpd.GeoSeries([b], crs="EPSG:4326").to_crs("EPSG:3857").iloc[0],
            )
            for s, b in srcs
        ]

        yr_count = 0
        for z in range(zoom_min, zoom_max + 1):
            x0, y1 = _lonlat_to_tile(min_lon, min_lat, z)
            x1, y0 = _lonlat_to_tile(max_lon, max_lat, z)
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
                    tb = _tile_bounds_3857(z, x, y)
                    t_geom = box(*tb)
                    if not full_3857.intersects(t_geom):
                        continue

                    dst_trans = from_bounds(*tb, 256, 256)
                    canvas = np.zeros((256, 256), dtype=np.uint8)
                    tmp_tile = np.zeros((256, 256), dtype=np.uint8)
                    for src, v_bounds in src_items:
                        if not v_bounds.intersects(t_geom):
                            continue
                        tmp_tile.fill(0)
                        reproject(
                            source=rasterio.band(src, 1),
                            destination=tmp_tile,
                            src_transform=src.transform,
                            src_crs=src.crs,
                            dst_transform=dst_trans,
                            dst_crs="EPSG:3857",
                            resampling=Resampling.nearest,
                            src_nodata=0,
                            dst_nodata=0,
                        )
                        mask_nz = tmp_tile > 0
                        canvas[mask_nz] = tmp_tile[mask_nz]

                    # Clip strictly to Rostov + Krasnodar union
                    inside_mask = geometry_mask([full_3857], out_shape=(256, 256), transform=dst_trans, invert=True)
                    canvas[~inside_mask] = 0
                    idx_arr = lut[canvas]
                    if not np.any(idx_arr):
                        continue

                    png_bytes = encode_indexed_png(idx_arr)
                    cur.execute(
                        "INSERT INTO tiles (year, zoom_level, tile_column, tile_row, tile_data) VALUES (?, ?, ?, ?, ?)",
                        (year, z, x, y, png_bytes),
                    )
                    yr_count += 1

        for src, _ in srcs:
            src.close()

        conn.commit()
        total_tiles += yr_count
        print(f"Year {year}: wrote {yr_count} tiles")

    conn.close()
    tmp_db.replace(OUT_MBTILES)
    write_boundaries(regions)
    size_mb = OUT_MBTILES.stat().st_size / (1024 * 1024)
    print(f"Saved {OUT_MBTILES} ({size_mb:.2f} MB, {total_tiles} tiles)")
    return OUT_MBTILES


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boundaries-only", action="store_true", help="Regenerate regional masks without the raster cache")
    if parser.parse_args().boundaries_only:
        write_boundaries(load_regions_3857())
    else:
        build_mbtiles()
