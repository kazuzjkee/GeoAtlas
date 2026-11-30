"""Regional WorldCover tiles backed by the shared, nearest-neighbor MBTiles."""
import gzip
import io
import json
import math
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image
from shapely import box, intersects_xy, prepare
from shapely.geometry import shape


MAPS_DIR = Path(__file__).resolve().parent / "public" / "maps"
TILE_DB = MAPS_DIR / "worldcover_tiles.mbtiles"
BOUNDARIES_FILE = MAPS_DIR / "worldcover_boundaries.json.gz"
REGIONS = ("rostov", "krasnodar")
PRODUCTS = {"2020": "v100", "2021": "v200"}
CLASSES = {
    10: ("Деревья", "#006400"),
    20: ("Кустарниковая растительность", "#ffbb22"),
    30: ("Травянистая растительность", "#ffff4c"),
    40: ("Сельскохозяйственные земли", "#f096ff"),
    50: ("Застроенные территории", "#fa0000"),
    60: ("Голые и малорастительные поверхности", "#b4b4b4"),
    70: ("Снег и лёд", "#f0f0f0"),
    80: ("Постоянные водоёмы", "#0064c8"),
    90: ("Травянистые заболоченные территории", "#0096a0"),
    95: ("Мангровая растительность", "#00cf75"),
    100: ("Мхи и лишайники", "#fae6a0"),
}
PALETTE_INDEX = {code: idx for idx, code in enumerate(CLASSES, start=1)}
CLASS_CODES = (None, *CLASSES)
WEBMERCATOR_HALF = 20037508.342789244
SOURCE_RESOLUTION_M = 10
TILE_SIZE = 256
MIN_ZOOM = 6
MAX_ZOOM = 11


def _empty_tile() -> bytes:
    output = io.BytesIO()
    Image.new("RGBA", (1, 1)).save(output, format="PNG")
    return output.getvalue()


TRANSPARENT_PNG = _empty_tile()


def raster_metadata(bounds: list) -> dict:
    latitudes = sorted(abs(lat) for lat, _ in bounds)
    return {
        "source_resolution_m": SOURCE_RESOLUTION_M,
        "tile_size_px": TILE_SIZE,
        "min_native_zoom": MIN_ZOOM,
        "max_native_zoom": MAX_ZOOM,
        "native_pixel_size_m": [
            round(ground_resolution(latitudes[-1], MAX_ZOOM), 1),
            round(ground_resolution(latitudes[0], MAX_ZOOM), 1),
        ],
        "point_sample_zoom": MAX_ZOOM,
        "resampling": "nearest",
    }


def ground_resolution(lat: float, zoom: int) -> float:
    return 2 * WEBMERCATOR_HALF * math.cos(math.radians(lat)) / (TILE_SIZE * (2 ** zoom))


@lru_cache(maxsize=1)
def _boundaries():
    with gzip.open(BOUNDARIES_FILE, "rt", encoding="utf-8") as file:
        data = json.load(file)
    if data["crs"] != "EPSG:3857":
        raise ValueError("Unexpected WorldCover boundary CRS")
    regions = {region: shape(data["regions"][region]) for region in REGIONS}
    for geometry in regions.values():
        prepare(geometry)
    return regions


def _tile_bounds(z: int, x: int, y: int) -> tuple:
    span = 2 * WEBMERCATOR_HALF / (2 ** z)
    west = -WEBMERCATOR_HALF + x * span
    north = WEBMERCATOR_HALF - y * span
    return west, north - span, west + span, north


def _source_tile(year: str, z: int, x: int, y: int) -> bytes | None:
    with closing(sqlite3.connect(f"{TILE_DB.as_uri()}?mode=ro", uri=True)) as conn:
        row = conn.execute(
            "SELECT tile_data FROM tiles WHERE year=? AND zoom_level=? AND tile_column=? AND tile_row=?",
            (year, z, x, y),
        ).fetchone()
    return row[0] if row else None


@lru_cache(maxsize=512)
def region_tile(region: str, year: str, z: int, x: int, y: int, class_id: int | None = None) -> bytes | None:
    if class_id is not None:
        png = region_tile(region, year, z, x, y)
        if png is None:
            return None
        with Image.open(io.BytesIO(png)) as image:
            indices = np.asarray(image)
            visible = indices == PALETTE_INDEX[class_id]
            return _encode_masked(image, indices, visible)

    geometry = _boundaries()[region]
    west, south, east, north = _tile_bounds(z, x, y)
    tile_box = box(west, south, east, north)
    if not geometry.intersects(tile_box):
        return None

    png = _source_tile(year, z, x, y)
    if png is None or geometry.covers(tile_box):
        return png

    # Rasterize at the centers of the existing tile pixels, preserving their class codes.
    centers = (np.arange(TILE_SIZE) + 0.5) / TILE_SIZE
    x_grid = west + (east - west) * centers[np.newaxis, :]
    y_grid = north - (north - south) * centers[:, np.newaxis]
    visible = intersects_xy(geometry, x_grid, y_grid)
    with Image.open(io.BytesIO(png)) as image:
        return _encode_masked(image, np.asarray(image), visible)


def _encode_masked(image: Image.Image, indices: np.ndarray, visible: np.ndarray) -> bytes | None:
    masked = np.where(visible, indices, 0)
    if not np.any(masked):
        return None
    output = io.BytesIO()
    clipped = Image.fromarray(masked)
    clipped.putpalette(image.getpalette())
    clipped.save(output, format="PNG", transparency=0)
    return output.getvalue()


def sample_point(region: str, year: str, lat: float, lon: float) -> int | None:
    if abs(lat) >= 85.05112878:
        return None
    east = lon / 180 * WEBMERCATOR_HALF
    north = math.asinh(math.tan(math.radians(lat))) / math.pi * WEBMERCATOR_HALF

    # Check the exact coordinate as well as the tile pixel it falls into.
    if not intersects_xy(_boundaries()[region], east, north):
        return None

    pixel_span = 2 * WEBMERCATOR_HALF / (TILE_SIZE * (2 ** MAX_ZOOM))
    x, px = divmod(int((east + WEBMERCATOR_HALF) / pixel_span), TILE_SIZE)
    y, py = divmod(int((WEBMERCATOR_HALF - north) / pixel_span), TILE_SIZE)
    png = region_tile(region, year, MAX_ZOOM, x, y)
    if png is None:
        return None
    with Image.open(io.BytesIO(png)) as image:
        return CLASS_CODES[image.getpixel((px, py))]


@lru_cache(maxsize=8)
def _inspect_archive_cached(path: str, size: int, modified_ns: int, boundary_modified_ns: int) -> dict:
    try:
        with closing(sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)) as conn:
            columns = {row[1] for row in conn.execute("PRAGMA table_info(tiles)")}
            if not {"year", "zoom_level", "tile_column", "tile_row", "tile_data"} <= columns:
                raise ValueError("Неверная схема таблицы tiles")
            metadata = dict(conn.execute("SELECT name, value FROM metadata"))
            products = json.loads(metadata.get("products", "{}"))
            if metadata.get("format") != "png" or metadata.get("maxzoom") != str(MAX_ZOOM):
                raise ValueError("Неверный формат или масштаб MBTiles")
            if any(PRODUCTS[year] not in products.get(year, "") for year in PRODUCTS):
                raise ValueError("Отсутствуют версии WorldCover 2020 v100 и 2021 v200")
            for year in PRODUCTS:
                row = conn.execute("SELECT tile_data FROM tiles WHERE year=? AND zoom_level=6 AND tile_column=39 AND tile_row=22", (year,)).fetchone()
                if not row:
                    raise ValueError(f"Не найден контрольный тайл {year}")
                with Image.open(io.BytesIO(row[0])) as image:
                    image.verify()
        with gzip.open(BOUNDARIES_FILE, "rt", encoding="utf-8") as file:
            boundaries = json.load(file)
        if boundaries.get("crs") != "EPSG:3857" or set(boundaries.get("regions", {})) != set(REGIONS):
            raise ValueError("Неверный охват маски регионов")
        return {"ok": True, "reason": "", "years": list(PRODUCTS), "regions": list(REGIONS),
                "size_mb": round(size / (1024 * 1024), 1)}
    except (OSError, sqlite3.DatabaseError, ValueError, KeyError, json.JSONDecodeError) as exc:
        return {"ok": False, "reason": str(exc), "years": [], "regions": [],
                "size_mb": round(size / (1024 * 1024), 1)}


def archive_health() -> dict:
    """Quick cached schema/version/sample check for the same archive used by tile and point APIs."""
    if not TILE_DB.is_file() or not BOUNDARIES_FILE.is_file():
        return {"ok": False, "reason": "Архив или маска отсутствует", "years": [], "regions": [], "size_mb": None}
    stat = TILE_DB.stat()
    return _inspect_archive_cached(str(TILE_DB), stat.st_size, stat.st_mtime_ns, BOUNDARIES_FILE.stat().st_mtime_ns)
