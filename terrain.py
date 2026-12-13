"""Read private regional Terrarium MBTiles without raster ETL dependencies."""
from __future__ import annotations

from collections import OrderedDict
from functools import lru_cache
import io
import math
import os
import sqlite3
import threading
from pathlib import Path

from PIL import Image

REGIONS = ("rostov", "krasnodar")
HALF = 20037508.342789244
SOURCE_RESOLUTION = "1 arc-second (about 30 m at the equator)"
BASE_DIR = Path(__file__).resolve().parent
_THREAD_CONNS = threading.local()
_MAX_THREAD_CONNS = 24


def _ro_conn(path: Path) -> sqlite3.Connection:
    """Reuse a thread-local read-only MBTiles connection without holding locks across I/O."""
    cache: OrderedDict[str, tuple[int, int, sqlite3.Connection]] | None = getattr(_THREAD_CONNS, "mbtiles", None)
    if cache is None:
        cache = OrderedDict()
        _THREAD_CONNS.mbtiles = cache
    stat = path.stat()
    key = str(path.resolve())
    entry = cache.get(key)
    if entry is not None:
        size, mtime_ns, conn = entry
        if size == stat.st_size and mtime_ns == stat.st_mtime_ns:
            cache.move_to_end(key)
            return conn
        try:
            conn.close()
        except Exception:
            pass
        cache.pop(key, None)
    conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, check_same_thread=True)
    cache[key] = (stat.st_size, stat.st_mtime_ns, conn)
    if len(cache) > _MAX_THREAD_CONNS:
        _, (_, _, old_conn) = cache.popitem(last=False)
        try:
            old_conn.close()
        except Exception:
            pass
    return conn


def close_cached_connections() -> None:
    """Close thread-local cached MBTiles connections on the calling thread."""
    cache: OrderedDict[str, tuple[int, int, sqlite3.Connection]] | None = getattr(_THREAD_CONNS, "mbtiles", None)
    if not cache:
        return
    while cache:
        _, (_, _, conn) = cache.popitem(last=False)
        try:
            conn.close()
        except Exception:
            pass


def builtin_terrain_dir() -> Path:
    env_dir = os.environ.get("GEOATLAS_TERRAIN_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return BASE_DIR / "geodata" / "terrain"


def archive(region: str, layer: str = "dem") -> Path:
    """Resolve regional MBTiles path: data override first, then immutable image terrain dir."""
    filename = f"{region}.mbtiles" if layer in ("", "dem") else f"{region}_{layer}.mbtiles"
    data_root = Path(os.environ.get("GEOATLAS_DATA_DIR", BASE_DIR / "data"))
    data_candidate = data_root / "terrain" / filename
    if data_candidate.is_file():
        return data_candidate
    builtin_candidate = builtin_terrain_dir() / filename
    if builtin_candidate.is_file():
        return builtin_candidate
    return data_candidate


def available_layers(region: str) -> list[str]:
    """List installed terrain/morphometric layers for a region."""
    layers: list[str] = []
    if archive(region, "dem").is_file():
        layers.append("dem")
    for candidate_dir in (
        Path(os.environ.get("GEOATLAS_DATA_DIR", BASE_DIR / "data")) / "terrain",
        builtin_terrain_dir(),
    ):
        if candidate_dir.is_dir():
            prefix = f"{region}_"
            for item in sorted(candidate_dir.glob(f"{prefix}*.mbtiles")):
                lname = item.stem[len(prefix):]
                if lname and lname not in layers:
                    layers.append(lname)
    return layers


@lru_cache(maxsize=32)
def _metadata_cached(path_str: str, size: int, mtime_ns: int, region: str, layer: str) -> dict | None:
    path = Path(path_str)
    try:
        db = _ro_conn(path)
        data = dict(db.execute("SELECT name,value FROM metadata"))
        if data.get("encoding") not in ("terrarium", "quantized_uint8", "mvt") or data.get("region") != region:
            return None
        data["minzoom"] = int(data["minzoom"])
        data["maxzoom"] = int(data["maxzoom"])
        data["size_bytes"] = size
        data["version"] = f"{size:x}-{mtime_ns:x}"
        data["source_resolution"] = SOURCE_RESOLUTION
        data["layer"] = layer
        return data
    except (OSError, sqlite3.Error, ValueError, KeyError):
        return None


def metadata(region: str, layer: str = "dem") -> dict | None:
    path = archive(region, layer=layer)
    if not path.is_file():
        return None
    try:
        stat = path.stat()
        cached = _metadata_cached(str(path.resolve()), stat.st_size, stat.st_mtime_ns, region, layer)
    except OSError:
        return None
    if cached is None:
        return None
    return {**cached, "available_layers": available_layers(region)}


def tile(region: str, z: int, x: int, y: int, layer: str = "dem") -> bytes | None:
    path = archive(region, layer=layer)
    if not path.is_file():
        return None
    db = _ro_conn(path)
    row = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                     (z, x, (1 << z) - 1 - y)).fetchone()
    return row[0] if row else None


def ground_resolution(lat: float, zoom: int) -> float:
    return 2 * HALF * math.cos(math.radians(lat)) / (256 * (1 << zoom))


def point(region: str, lat: float, lon: float, zoom: int) -> float | None:
    if abs(lat) >= 85.05112878:
        return None
    fraction_x = (lon + 180) / 360 * (1 << zoom)
    fraction_y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * (1 << zoom)
    x, y = math.floor(fraction_x), math.floor(fraction_y)
    if not (0 <= x < (1 << zoom) and 0 <= y < (1 << zoom)):
        return None
    png = tile(region, zoom, x, y)
    if png is None:
        return None
    with Image.open(io.BytesIO(png)) as image:
        pixel = image.convert("RGBA").getpixel((min(255, int((fraction_x - x) * 256)),
                                                 min(255, int((fraction_y - y) * 256))))
    if pixel[3] == 0:
        return None
    return pixel[0] * 256 + pixel[1] + pixel[2] / 256 - 32768


def hypsometric_png(png: bytes) -> bytes:
    """Color an existing DEM tile; preserve NoData alpha and negative heights."""
    import numpy as np

    with Image.open(io.BytesIO(png)) as image:
        rgba = np.asarray(image.convert("RGBA"))
    height = rgba[:, :, 0].astype(np.float32) * 256 + rgba[:, :, 1] + rgba[:, :, 2] / 256 - 32768
    stops = [(-500, (26, 82, 143)), (0, (70, 141, 174)), (200, (113, 168, 115)),
             (500, (202, 190, 122)), (1000, (180, 125, 86)), (2000, (123, 86, 73)),
             (4000, (238, 239, 235))]
    output = np.empty_like(rgba)
    for channel in range(3):
        output[:, :, channel] = np.interp(height, [item[0] for item in stops],
                                          [item[1][channel] for item in stops]).astype(np.uint8)
    output[:, :, 3] = rgba[:, :, 3]
    result = io.BytesIO()
    Image.fromarray(output, "RGBA").save(result, format="PNG", optimize=True)
    return result.getvalue()


def distance_m(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    a1, a2 = math.radians(a_lat), math.radians(b_lat)
    dlat, dlon = a2 - a1, math.radians(b_lon - a_lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(a1) * math.cos(a2) * math.sin(dlon / 2) ** 2
    return 2 * 6371008.8 * math.asin(min(1, math.sqrt(h)))


def profile(region: str, start: tuple[float, float], end: tuple[float, float], zoom: int) -> dict:
    length = distance_m(*start, *end)
    pixel_size = ground_resolution((start[0] + end[0]) / 2, zoom)
    count = min(256, max(2, math.floor(length / pixel_size) + 1))
    def vector(pair):
        latitude, longitude = map(math.radians, pair)
        return (math.cos(latitude) * math.cos(longitude),
                math.cos(latitude) * math.sin(longitude), math.sin(latitude))
    first, last = vector(start), vector(end)
    omega = math.acos(max(-1, min(1, sum(a * b for a, b in zip(first, last)))))
    tile_images: dict[tuple[int, int], Image.Image | None] = {}
    samples = []
    try:
        for index in range(count):
            fraction = index / (count - 1)
            if omega > 1e-10:
                a = math.sin((1 - fraction) * omega) / math.sin(omega)
                b = math.sin(fraction * omega) / math.sin(omega)
                xx, yy, zz = (a * first[j] + b * last[j] for j in range(3))
                lat = math.degrees(math.atan2(zz, math.hypot(xx, yy)))
                lon = math.degrees(math.atan2(yy, xx))
            else:
                lat = start[0] + (end[0] - start[0]) * fraction
                lon = start[1] + (end[1] - start[1]) * fraction
            height = None
            if abs(lat) < 85.05112878:
                fraction_x = (lon + 180) / 360 * (1 << zoom)
                fraction_y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * (1 << zoom)
                tx, ty = math.floor(fraction_x), math.floor(fraction_y)
                if 0 <= tx < (1 << zoom) and 0 <= ty < (1 << zoom):
                    if (tx, ty) not in tile_images:
                        png = tile(region, zoom, tx, ty)
                        if png is None:
                            tile_images[(tx, ty)] = None
                        else:
                            with Image.open(io.BytesIO(png)) as raw_img:
                                tile_images[(tx, ty)] = raw_img.convert("RGBA")
                    rgba_img = tile_images[(tx, ty)]
                    if rgba_img is not None:
                        pixel = rgba_img.getpixel((
                            min(255, int((fraction_x - tx) * 256)),
                            min(255, int((fraction_y - ty) * 256)),
                        ))
                        if pixel[3] != 0:
                            height = pixel[0] * 256 + pixel[1] + pixel[2] / 256 - 32768
            samples.append({"distance_m": round(length * fraction, 1), "lat": round(lat, 6),
                            "lon": round(lon, 6), "elevation_m": height})
    finally:
        for img in tile_images.values():
            if img is not None:
                img.close()
    heights = [item["elevation_m"] for item in samples if item["elevation_m"] is not None]
    return {"length_m": round(length, 1), "sample_step_m": round(length / (count - 1), 1),
            "pixel_resolution_m": round(pixel_size, 1), "min_m": min(heights) if heights else None,
            "max_m": max(heights) if heights else None, "range_m": max(heights) - min(heights) if heights else None,
            "nodata_count": count - len(heights), "samples": samples}


def _decode_morphometry_array(layer: str, code: "np.ndarray") -> "np.ndarray":
    import numpy as np

    arr = code.astype(np.float32)
    out = np.full(arr.shape, np.nan, dtype=np.float32)
    valid = arr > 0
    if layer == "slope":
        out[valid] = (arr[valid] - 1.0) * (90.0 / 249.0)
    elif layer == "aspect":
        flat = arr == 1
        out[flat] = -1.0
        sloped = arr >= 2
        out[sloped] = (arr[sloped] - 2.0) * (360.0 / 253.0)
    elif layer == "tri":
        out[valid] = 500.0 * ((arr[valid] - 1.0) / 249.0) ** 2
    elif layer == "relief":
        out[valid] = 1000.0 * ((arr[valid] - 1.0) / 249.0) ** 2
    return out


def colorize_morphometry_png(layer: str, png: bytes) -> bytes:
    """Color quantized uint8 morphometry tile into RGBA PNG preserving NoData transparency."""
    import numpy as np

    with Image.open(io.BytesIO(png)) as image:
        code = np.asarray(image.convert("L"))
    vals = _decode_morphometry_array(layer, code)
    rgba = np.zeros((*code.shape, 4), dtype=np.uint8)
    valid = code > 0
    rgba[:, :, 3] = np.where(valid, 255, 0).astype(np.uint8)

    if layer == "slope":
        palette = [
            (0.0, 5.0, (209, 250, 229)),
            (5.0, 15.0, (253, 224, 71)),
            (15.0, 25.0, (251, 146, 60)),
            (25.0, 35.0, (239, 68, 68)),
            (35.0, 91.0, (127, 29, 29)),
        ]
        for lo, hi, rgb in palette:
            mask = valid & (vals >= lo) & (vals < hi)
            for c in range(3):
                rgba[:, :, c] = np.where(mask, rgb[c], rgba[:, :, c])
    elif layer == "aspect":
        flat = code == 1
        for c, col in enumerate((148, 163, 184)):
            rgba[:, :, c] = np.where(flat, col, rgba[:, :, c])
        stops = [
            (0.0, (239, 68, 68)),
            (45.0, (249, 115, 22)),
            (90.0, (234, 179, 8)),
            (135.0, (34, 197, 94)),
            (180.0, (6, 182, 212)),
            (225.0, (59, 130, 246)),
            (270.0, (139, 92, 246)),
            (315.0, (236, 72, 153)),
            (360.0, (239, 68, 68)),
        ]
        sloped = code >= 2
        az = np.where(sloped, vals, 0.0)
        for c in range(3):
            interp = np.interp(az, [s[0] for s in stops], [s[1][c] for s in stops]).astype(np.uint8)
            rgba[:, :, c] = np.where(sloped, interp, rgba[:, :, c])
    elif layer == "tri":
        stops = [(0.0, (248, 250, 252)), (5.0, (254, 215, 170)), (20.0, (249, 115, 22)),
                 (60.0, (190, 18, 60)), (150.0, (88, 28, 135))]
        safe = np.where(valid, vals, 0.0)
        for c in range(3):
            interp = np.interp(safe, [s[0] for s in stops], [s[1][c] for s in stops]).astype(np.uint8)
            rgba[:, :, c] = np.where(valid, interp, 0)
    elif layer == "relief":
        stops = [(0.0, (236, 253, 245)), (15.0, (110, 231, 183)), (50.0, (250, 204, 21)),
                 (150.0, (234, 88, 12)), (400.0, (127, 29, 29))]
        safe = np.where(valid, vals, 0.0)
        for c in range(3):
            interp = np.interp(safe, [s[0] for s in stops], [s[1][c] for s in stops]).astype(np.uint8)
            rgba[:, :, c] = np.where(valid, interp, 0)
    else:
        raise ValueError(f"Unsupported morphometry layer: {layer}")

    result = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(result, format="PNG", optimize=True)
    return result.getvalue()


def morphometry_point(region: str, lat: float, lon: float, layer: str, zoom: int | None = None) -> float | None:
    if abs(lat) >= 85.05112878:
        return None
    meta = metadata(region, layer=layer)
    if not meta:
        return None
    z = zoom if zoom is not None else meta["maxzoom"]
    fraction_x = (lon + 180) / 360 * (1 << z)
    fraction_y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * (1 << z)
    x, y = math.floor(fraction_x), math.floor(fraction_y)
    if not (0 <= x < (1 << z) and 0 <= y < (1 << z)):
        return None
    png = tile(region, z, x, y, layer=layer)
    if png is None:
        return None
    with Image.open(io.BytesIO(png)) as image:
        code = image.convert("L").getpixel((min(255, int((fraction_x - x) * 256)),
                                            min(255, int((fraction_y - y) * 256))))
    if code == 0:
        return None
    import numpy as np
    val = float(_decode_morphometry_array(layer, np.array([code], dtype=np.uint8))[0])
    return round(val, 2)
