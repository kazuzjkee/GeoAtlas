"""Build regional Copernicus GLO-30 Terrarium MBTiles outside the public tree.

ETL dependencies (rasterio/pyproj) are imported only when building. The output
belongs in GEOATLAS_DATA_DIR/terrain, a persistent private Docker volume.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import math
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parents[1]
BOUNDARIES = BASE / "public" / "maps" / "worldcover_boundaries.json.gz"
S3 = "https://copernicus-dem-30m.s3.amazonaws.com"
HALF = 20037508.342789244
SOURCE = "Copernicus DEM GLO-30 Public, 2021 release, DSM, EGM2008 heights"
NOTICE = ("produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and "
          "© Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS "
          "by the European Union and ESA; all rights reserved.")


def terrarium_encode(height):
    """Return 8-bit RGB components for a height in metres (1/256 m quantum)."""
    value = max(0, min(65535.996, float(height) + 32768))
    whole = math.floor(value)
    return whole // 256, whole % 256, min(255, round((value - whole) * 256))


def terrarium_decode(red: int, green: int, blue: int) -> float:
    return red * 256 + green + blue / 256 - 32768


def tile_bounds(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    span = 2 * HALF / (1 << z)
    west = -HALF + x * span
    north = HALF - y * span
    return west, north - span, west + span, north


def _download(url: str, dest: Path) -> str:
    """Atomic, reusable download with a stored SHA-256 checksum."""
    digest_file = dest.with_suffix(dest.suffix + ".sha256")
    expected_length = None
    expected_md5 = None
    for attempt in range(4):
        try:
            with urlopen(Request(url, method="HEAD"), timeout=30) as response:
                expected_length = int(response.headers["Content-Length"])
                etag = response.headers.get("ETag", "").strip('"')
                expected_md5 = etag if len(etag) == 32 and all(c in "0123456789abcdef" for c in etag.lower()) else None
            break
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    if dest.is_file() and digest_file.is_file():
        with dest.open("rb") as cached:
            digest = hashlib.file_digest(cached, "sha256").hexdigest()
        if dest.stat().st_size == expected_length and digest == digest_file.read_text(encoding="ascii").strip():
            return digest
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = dest.with_suffix(dest.suffix + ".partial")
    digest = hashlib.sha256()
    for attempt in range(4):
        try:
            digest = hashlib.sha256()
            md5 = hashlib.md5()  # S3 single-part ETag verification; never used for security.
            length = 0
            with urlopen(url, timeout=90) as response, temporary.open("wb") as output:
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
                    md5.update(chunk)
                    length += len(chunk)
            if length != expected_length or (expected_md5 and md5.hexdigest() != expected_md5):
                raise OSError(f"Incomplete or mismatched source: {url} ({length}/{expected_length} bytes)")
            break
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    temporary.replace(dest)
    digest_file.write_text(digest.hexdigest() + "\n", encoding="ascii")
    return digest.hexdigest()


def _region_geometry(region: str):
    from shapely.geometry import shape

    with gzip.open(BOUNDARIES, "rt", encoding="utf-8") as source:
        data = json.load(source)
    if data.get("crs") != "EPSG:3857" or region not in data.get("regions", {}):
        raise ValueError("Missing verified regional boundary")
    return shape(data["regions"][region]).buffer(10000)  # 10 km natural edge buffer


def _source_cells(geometry, cache: Path):
    from pyproj import Transformer
    from shapely.geometry import box
    from shapely.ops import transform

    listing = cache / "tileList.txt"
    _download(S3 + "/tileList.txt", listing)
    available = set(listing.read_text(encoding="utf-8").split())
    to_lonlat = Transformer.from_crs(3857, 4326, always_xy=True).transform
    footprint = transform(to_lonlat, geometry)
    west, south, east, north = footprint.bounds
    cells = []
    for lat in range(math.floor(south), math.ceil(north)):
        for lon in range(math.floor(west), math.ceil(east)):
            if not footprint.intersects(box(lon, lat, lon + 1, lat + 1)):
                continue
            name = f"Copernicus_DSM_COG_10_N{lat:02d}_00_E{lon:03d}_00_DEM"
            if name not in available:
                raise ValueError(f"GLO-30 public cell is unavailable: {name}")
            cells.append((name, box(lon, lat, lon + 1, lat + 1)))
    return cells


def _tile_indices(geometry, zoom: int):
    from shapely.geometry import box

    west, south, east, north = geometry.bounds
    span = 2 * HALF / (1 << zoom)
    min_x = max(0, int((west + HALF) // span))
    max_x = min((1 << zoom) - 1, int((east + HALF) // span))
    min_y = max(0, int((HALF - north) // span))
    max_y = min((1 << zoom) - 1, int((HALF - south) // span))
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            if geometry.intersects(box(*tile_bounds(zoom, x, y))):
                yield x, y


def _encode_png(elevations):
    import numpy as np
    from PIL import Image

    valid = np.isfinite(elevations)
    shifted = np.clip(np.where(valid, elevations, 0) + 32768, 0, 65535.996)
    whole = np.floor(shifted).astype(np.uint32)
    rgba = np.empty((*elevations.shape, 4), dtype=np.uint8)
    rgba[..., 0] = whole >> 8
    rgba[..., 1] = whole & 255
    rgba[..., 2] = np.clip(np.rint((shifted - whole) * 256), 0, 255).astype(np.uint8)
    rgba[..., 3] = np.where(valid, 255, 0).astype(np.uint8)
    output = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(output, format="PNG", optimize=True)
    return output.getvalue() if valid.any() else None


def build(region: str, cache: Path, output: Path, min_zoom: int, max_zoom: int, remote: bool):
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_bounds
    from rasterio.warp import reproject, transform_bounds
    from shapely.geometry import box
    from shapely.ops import transform, unary_union
    from pyproj import Transformer

    region_geometry = _region_geometry(region)
    cells = _source_cells(region_geometry, cache)
    to_mercator = Transformer.from_crs(4326, 3857, always_xy=True).transform
    # Keep whole source cells around the region so terrain does not form cliffs
    # at municipal or 10 km buffer edges when the camera is tilted.
    geometry = unary_union([transform(to_mercator, footprint) for _, footprint in cells])
    sources = []
    checksums = {}
    for name, footprint in cells:
        url = f"{S3}/{name}/{name}.tif"
        if remote:
            path = "/vsicurl/" + url
        else:
            path = cache / (name + ".tif")
            checksums[name] = _download(url, path)
        sources.append((rasterio.open(path), footprint))
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".building.mbtiles")
    if output.is_file():
        with closing(sqlite3.connect(f"{output.as_uri()}?mode=ro", uri=True)) as existing:
            old_meta = dict(existing.execute("SELECT name,value FROM metadata"))
            if (existing.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                    and old_meta.get("tile_coverage") == "source_cells"
                    and old_meta.get("maxzoom") == str(max_zoom)):
                print(f"Reusing verified archive: {output}", flush=True)
                for src, _ in sources:
                    src.close()
                return
    try:
        with closing(sqlite3.connect(temporary)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS metadata(name TEXT PRIMARY KEY, value TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS tiles(zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB, PRIMARY KEY(zoom_level,tile_column,tile_row))")
            meta = {"name": f"GeoAtlas {region} terrain", "format": "png", "encoding": "terrarium",
                    "minzoom": str(min_zoom), "maxzoom": str(max_zoom), "tile_size": "256",
                    "source": SOURCE, "notice": NOTICE, "region": region,
                    "resampling": "bilinear", "source_selection_buffer_m": "10000", "tile_coverage": "source_cells",
                    "source_sha256": json.dumps(checksums, sort_keys=True)}
            db.executemany("INSERT OR REPLACE INTO metadata VALUES (?,?)", meta.items())
            minimum, maximum = math.inf, -math.inf
            with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
                for zoom in range(min_zoom, max_zoom + 1):
                    count = 0
                    for x, y in _tile_indices(geometry, zoom):
                        if db.execute("SELECT 1 FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                                      (zoom, x, (1 << zoom) - 1 - y)).fetchone():
                            count += 1
                            continue
                        bounds = tile_bounds(zoom, x, y)
                        lonlat = box(*transform_bounds("EPSG:3857", "EPSG:4326", *bounds))
                        elevations = np.full((256, 256), np.nan, dtype=np.float32)
                        transform = from_bounds(*bounds, 256, 256)
                        for src, footprint in sources:
                            if not footprint.intersects(lonlat):
                                continue
                            part = np.full((256, 256), np.nan, dtype=np.float32)
                            reproject(rasterio.band(src, 1), part, src_transform=src.transform,
                                      src_crs=src.crs, dst_transform=transform, dst_crs="EPSG:3857",
                                      src_nodata=src.nodata, dst_nodata=np.nan,
                                      resampling=Resampling.bilinear)
                            elevations = np.where(np.isfinite(elevations), elevations, part)
                        png = _encode_png(elevations)
                        if png:
                            finite = elevations[np.isfinite(elevations)]
                            minimum = min(minimum, float(finite.min()))
                            maximum = max(maximum, float(finite.max()))
                            db.execute("INSERT INTO tiles VALUES (?,?,?,?)", (zoom, x, (1 << zoom) - 1 - y, png))
                            count += 1
                    db.commit()
                    print(f"{region}: z={zoom}, tiles={count}", flush=True)
            if minimum <= maximum:
                db.executemany("INSERT OR REPLACE INTO metadata VALUES (?,?)",
                               [("min_elevation_m", str(round(minimum, 1))),
                                ("max_elevation_m", str(round(maximum, 1)))])
                db.commit()
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        temporary.replace(output)
        print(f"{output}: {output.stat().st_size / 1048576:.1f} MiB", flush=True)
    finally:
        for src, _ in sources:
            src.close()


def prefetch(regions: list[str], cache: Path, workers: int):
    """Fetch each required COG once, with SHA-256 files for safe reuse."""
    names = {name for region in regions for name, _ in _source_cells(_region_geometry(region), cache)}
    def fetch(name):
        url = f"{S3}/{name}/{name}.tif"
        return name, _download(url, cache / f"{name}.tif")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fetch, name) for name in sorted(names)]
        for index, future in enumerate(as_completed(futures), 1):
            name, _ = future.result()
            print(f"Cached {index}/{len(names)}: {name}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("region", choices=("rostov", "krasnodar", "both"))
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "geoatlas_copdem30_cache")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--min-zoom", type=int, default=6)
    parser.add_argument("--max-zoom", type=int, default=11)
    parser.add_argument("--remote", action="store_true", help="Use HTTP range reads; skips source TIFF download and SHA-256")
    parser.add_argument("--prefetch-only", action="store_true", help="Download and checksum source COGs without building MBTiles")
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()
    if not 0 <= args.min_zoom <= args.max_zoom <= 13:
        parser.error("Require 0 <= min-zoom <= max-zoom <= 13")
    if not 1 <= args.workers <= 24:
        parser.error("Require 1 <= workers <= 24")
    if args.prefetch_only:
        prefetch(["rostov", "krasnodar"] if args.region == "both" else [args.region], args.cache, args.workers)
        return
    if args.region == "both":
        parser.error("Build one regional archive at a time; use 'both' only with --prefetch-only")
    root = Path(os.environ.get("GEOATLAS_DATA_DIR", BASE / "data"))
    output = args.output or root / "terrain" / f"{args.region}.mbtiles"
    build(args.region, args.cache, output, args.min_zoom, args.max_zoom, args.remote)


if __name__ == "__main__":
    main()
