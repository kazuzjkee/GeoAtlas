"""Spatial analysis, settlements lookup, zonal DEM/WorldCover, and comparison engine for /laboratory."""
from __future__ import annotations

import html
import io
import json
import math
import re
import sqlite3
import threading
from collections import OrderedDict
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from PIL import Image, ImageDraw
from pyproj import Transformer
from shapely.geometry import Point, mapping, shape
from shapely.validation import make_valid


def shp_transform(func, geom):
    """Vectorized Shapely 2.x coordinate transform without deprecated shapely.ops.transform."""
    return shapely.transform(geom, lambda coords: np.column_stack(func(coords[:, 0], coords[:, 1])))

import terrain
import terrain_contours
import terrain_metrics

BASE_DIR = Path(__file__).resolve().parent
ALBERS_CRS = "+proj=aea +lat_0=0 +lon_0=41 +lat_1=44 +lat_2=48 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
_TO_AEA = Transformer.from_crs("EPSG:4326", ALBERS_CRS, always_xy=True)
_TO_WGS = Transformer.from_crs(ALBERS_CRS, "EPSG:4326", always_xy=True)
_TO_MERC = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)

MAX_GEOJSON_BYTES = 512 * 1024
MAX_FEATURES = 200
MAX_VERTICES = 2000
MAX_ANALYSIS_AREA_KM2 = 50000.0
HALF = terrain.HALF

_WC_RGB_TO_CODE = {
    (0, 100, 0): 10,
    (255, 187, 34): 20,
    (255, 255, 76): 30,
    (240, 150, 255): 40,
    (250, 0, 0): 50,
    (180, 180, 180): 60,
    (240, 240, 240): 70,
    (0, 100, 200): 80,
    (0, 150, 160): 90,
    (0, 207, 117): 95,
    (250, 230, 160): 100,
}

_WC_NAMES = {
    10: "Деревья",
    20: "Кустарники",
    30: "Травы",
    40: "Пашня",
    50: "Застройка",
    60: "Голые пов.",
    70: "Снег и лёд",
    80: "Водоёмы",
    90: "Болота",
    95: "Мангровая раст.",
    100: "Мхи и лишайники",
}

_TAG_RE = re.compile(r"<[^>]+>")
_SPATIAL_SEMAPHORE = threading.BoundedSemaphore(4)
_LAB_CACHE_LOCK = threading.Lock()
_MUNI_GEOM_CACHE: "OrderedDict[tuple[str, int, int], list[tuple[dict[str, Any], Any, tuple[float, float, float, float], float]]]" = OrderedDict()
_CENTERS_CACHE: dict[str, tuple[int, list[dict[str, Any]]]] = {}


def _get_cached_municipalities(region: str, region_bundle: dict[str, Any]) -> list[tuple[dict[str, Any], Any, tuple[float, float, float, float], float]]:
    features = region_bundle.get("features", [])
    key = (region, id(region_bundle), len(features))
    with _LAB_CACHE_LOCK:
        cached = _MUNI_GEOM_CACHE.get(key)
        if cached is not None:
            _MUNI_GEOM_CACHE.move_to_end(key)
            return cached
    built: list[tuple[dict[str, Any], Any, tuple[float, float, float, float], float]] = []
    for feat in features:
        m_wgs = shape(feat["geojson"])
        m_km2 = float(shp_transform(_TO_AEA.transform, m_wgs).area) / 1_000_000.0
        built.append((feat, m_wgs, m_wgs.bounds, m_km2))
    with _LAB_CACHE_LOCK:
        _MUNI_GEOM_CACHE[key] = built
        _MUNI_GEOM_CACHE.move_to_end(key)
        if len(_MUNI_GEOM_CACHE) > 8:
            _MUNI_GEOM_CACHE.popitem(last=False)
    return built


def _get_cached_centers(region: str) -> list[dict[str, Any]]:
    meta_path = BASE_DIR / "public" / "maps" / f"{region}_meta.json"
    if not meta_path.is_file():
        return []
    mtime_ns = meta_path.stat().st_mtime_ns
    with _LAB_CACHE_LOCK:
        cached = _CENTERS_CACHE.get(region)
        if cached is not None and cached[0] == mtime_ns:
            return cached[1]
    centers = json.loads(meta_path.read_text(encoding="utf-8")).get("EMBEDDED_CENTERS", [])
    with _LAB_CACHE_LOCK:
        _CENTERS_CACHE[region] = (mtime_ns, centers)
    return centers


def sanitize_text(value: Any, max_len: int = 200) -> str:
    if value is None:
        return ""
    cleaned = _TAG_RE.sub("", str(value))
    return html.unescape(cleaned).strip()[:max_len]


def _count_coords(coords: Any) -> tuple[int, bool]:
    if not isinstance(coords, (list, tuple)) or not coords:
        return 0, False
    if isinstance(coords[0], (int, float)):
        if len(coords) < 2:
            return 0, False
        lon, lat = float(coords[0]), float(coords[1])
        ok = math.isfinite(lon) and math.isfinite(lat) and -180.0 <= lon <= 180.0 and -85.05 <= lat <= 85.05
        return 1, ok
    total = 0
    for item in coords:
        cnt, ok = _count_coords(item)
        if not ok:
            return total + cnt, False
        total += cnt
    return total, True


def validate_geometry(geom_dict: dict[str, Any]) -> Any:
    if not isinstance(geom_dict, dict):
        raise ValueError("Ожидался объект GeoJSON Geometry")
    gtype = geom_dict.get("type")
    if gtype not in ("Point", "LineString", "Polygon", "MultiPolygon", "MultiLineString", "MultiPoint"):
        raise ValueError(f"Неподдерживаемый тип геометрии: {gtype}")
    cnt, ok = _count_coords(geom_dict.get("coordinates"))
    if not ok or cnt == 0:
        raise ValueError("Некорректные координаты геометрии (вне диапазона WGS84)")
    if cnt > MAX_VERTICES:
        raise ValueError(f"Превышен лимит вершин ({cnt} > {MAX_VERTICES})")
    geom = shape(geom_dict)
    if geom.is_empty:
        raise ValueError("Пустая геометрия")
    if not geom.is_valid:
        geom = make_valid(geom)
    if geom.is_empty:
        raise ValueError("Некорректная геометрия после проверки валидности")
    return geom


@lru_cache(maxsize=2)
def load_settlements(region: str) -> list[dict[str, Any]]:
    if region not in terrain.REGIONS:
        raise ValueError("Поддерживаются регионы: rostov, krasnodar")
    shp_path = BASE_DIR / "Py_Geo" / "shape" / region / "settlement-point.shp"
    if not shp_path.is_file():
        return []
    import geopandas as gpd
    gdf = gpd.read_file(shp_path)
    items: list[dict[str, Any]] = []
    for _, row in gdf.iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        name = sanitize_text(row.get("NAME") or row.get("NAME_RU") or "", 120)
        if not name:
            continue
        items.append({
            "name": name,
            "place": sanitize_text(row.get("PLACE") or "settlement", 40),
            "oktmo": sanitize_text(row.get("oktmo") or "", 16),
            "lat": round(float(geom.y), 5),
            "lon": round(float(geom.x), 5),
        })
    return items


def build_buffer(geom_dict: dict[str, Any], radius_m: float) -> dict[str, Any]:
    if not (10.0 <= float(radius_m) <= 50000.0):
        raise ValueError("Радиус буфера должен быть от 10 м до 50 000 м")
    with _SPATIAL_SEMAPHORE:
        geom = validate_geometry(geom_dict)
        c = geom.centroid
        aeqd_crs = f"+proj=aeqd +lat_0={c.y:.6f} +lon_0={c.x:.6f} +datum=WGS84 +units=m +no_defs"
        to_aeqd = Transformer.from_crs("EPSG:4326", aeqd_crs, always_xy=True)
        to_wgs_from_aeqd = Transformer.from_crs(aeqd_crs, "EPSG:4326", always_xy=True)
        geom_aeqd = shp_transform(to_aeqd.transform, geom)
        buf_aeqd = geom_aeqd.buffer(float(radius_m), quad_segs=24)
        buf_wgs = shp_transform(to_wgs_from_aeqd.transform, buf_aeqd)
        buf_aea = shp_transform(_TO_AEA.transform, buf_wgs)
        area_km2 = float(buf_aea.area) / 1_000_000.0
        ring = list(buf_wgs.geoms[0].exterior.coords) if buf_wgs.geom_type == "MultiPolygon" else list(buf_wgs.exterior.coords)
        _, perim_m = terrain_contours.geodesic_polygon_area_m2_and_perimeter_m([(p[1], p[0]) for p in ring])
        return {
            "geometry": mapping(buf_wgs),
            "radius_m": float(radius_m),
            "area_km2": round(area_km2, 3),
            "perimeter_km": round(perim_m / 1000.0, 3),
            "crs_note": (
                "Буфер построен в локальной равнопромежуточной азимутальной проекции (AEQD от центроида); "
                "площадь рассчитана в равновеликой проекции Альберса, периметр — по эллипсоиду WGS84."
            ),
        }


def _rasterize_polygon_coverage(poly_merc, z: int, x: int, y: int, scale: int = 4) -> np.ndarray:
    """Rasterize polygon into a 256x256 tile with fractional subpixel coverage in [0.0, 1.0]."""
    span = 2 * HALF / (1 << z)
    west = -HALF + x * span
    north = HALF - y * span
    px = span / (256.0 * scale)
    size = 256 * scale
    img = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(img)

    def draw_poly(p):
        ext = [((c[0] - west) / px, (north - c[1]) / px) for c in p.exterior.coords]
        if len(ext) >= 3:
            draw.polygon(ext, fill=1)
        for interior in p.interiors:
            hole = [((c[0] - west) / px, (north - c[1]) / px) for c in interior.coords]
            if len(hole) >= 3:
                draw.polygon(hole, fill=0)

    if poly_merc.geom_type == "Polygon":
        draw_poly(poly_merc)
    elif poly_merc.geom_type == "MultiPolygon":
        for sub in poly_merc.geoms:
            draw_poly(sub)
    arr = np.asarray(img, dtype=np.float32)
    return arr.reshape(256, scale, 256, scale).mean(axis=(1, 3))


def _zonal_dem_and_slope(region: str, poly_wgs, area_km2: float) -> dict[str, Any] | None:
    meta = terrain.metadata(region)
    if meta is None:
        return None
    maxz = int(meta["maxzoom"])
    zoom = maxz if area_km2 <= 1500.0 else (min(maxz, 10) if area_km2 <= 12000.0 else min(maxz, 9))
    poly_merc = shp_transform(_TO_MERC.transform, poly_wgs)
    minx, miny, maxx, maxy = poly_merc.bounds
    span = 2 * HALF / (1 << zoom)
    tx0 = max(0, int((minx + HALF) // span))
    tx1 = min((1 << zoom) - 1, int((maxx + HALF) // span))
    ty0 = max(0, int((HALF - maxy) // span))
    ty1 = min((1 << zoom) - 1, int((HALF - miny) // span))
    if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 120:
        zoom = max(int(meta["minzoom"]), zoom - 1)
        span = 2 * HALF / (1 << zoom)
        tx0 = max(0, int((minx + HALF) // span))
        tx1 = min((1 << zoom) - 1, int((maxx + HALF) // span))
        ty0 = max(0, int((HALF - maxy) // span))
        ty1 = min((1 << zoom) - 1, int((HALF - miny) // span))

    # Build stitched elevation grid for exact Horn 1981 slope calculation
    gw = (tx1 - tx0 + 1) * 256
    gh = (ty1 - ty0 + 1) * 256
    elev_grid = np.full((gh, gw), np.nan, dtype=np.float32)
    cov_grid = np.zeros((gh, gw), dtype=np.float32)

    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            r0, c0 = (ty - ty0) * 256, (tx - tx0) * 256
            cov_tile = _rasterize_polygon_coverage(poly_merc, zoom, tx, ty)
            if not np.any(cov_tile > 0.0):
                continue
            cov_grid[r0:r0 + 256, c0:c0 + 256] = cov_tile
            png = terrain.tile(region, zoom, tx, ty)
            if not png:
                continue
            arr = np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"), dtype=np.float32)
            valid_px = arr[:, :, 3] > 0
            elev = np.where(valid_px, arr[:, :, 0] * 256.0 + arr[:, :, 1] + arr[:, :, 2] / 256.0 - 32768.0, np.nan)
            elev_grid[r0:r0 + 256, c0:c0 + 256] = elev

    # Row-wise cos^2(lat) area weight * subpixel fractional coverage for Web Mercator (EPSG:3857)
    north_m = HALF - ty0 * span
    px_m_step = span / 256.0
    row_y_m = north_m - (np.arange(gh, dtype=np.float64) + 0.5) * px_m_step
    row_lat_rad = 2.0 * np.arctan(np.exp(row_y_m / 6378137.0)) - (np.pi / 2.0)
    row_weights = np.broadcast_to((np.cos(row_lat_rad) ** 2)[:, None], (gh, gw)) * cov_grid

    mask_grid = cov_grid > 0.0
    total_px = int(np.sum(mask_grid))
    if total_px == 0:
        return None
    inside_valid = mask_grid & np.isfinite(elev_grid)
    valid_vals = elev_grid[inside_valid]
    valid_w = row_weights[inside_valid]
    total_w = float(np.sum(row_weights[mask_grid]))
    valid_w_sum = float(np.sum(valid_w))
    valid_px = int(valid_vals.size)
    nodata_px = total_px - valid_px
    coverage_pct = round(100.0 * valid_w_sum / total_w, 1) if total_w > 0 else 0.0

    center_lat = float(poly_wgs.centroid.y)
    px_res_m = round(terrain.ground_resolution(center_lat, zoom), 1)
    if valid_px == 0:
        return {
            "available": True,
            "elev_min_m": None,
            "elev_max_m": None,
            "elev_mean_m": None,
            "elev_range_m": None,
            "coverage_pct": 0.0,
            "nodata_pixels": nodata_px,
            "sample_zoom": zoom,
            "pixel_resolution_m": px_res_m,
            "elevation_bins_pct": {},
            "slope_bins_pct": {},
        }

    # Area-weighted elevation histogram
    def _wpct(cond: np.ndarray) -> float:
        return round(100.0 * float(np.sum(valid_w[cond])) / valid_w_sum, 2) if valid_w_sum > 0 else 0.0

    e_bins = {
        "below_0": _wpct(valid_vals < 0.0),
        "0_100": _wpct((valid_vals >= 0.0) & (valid_vals < 100.0)),
        "100_200": _wpct((valid_vals >= 100.0) & (valid_vals < 200.0)),
        "200_500": _wpct((valid_vals >= 200.0) & (valid_vals < 500.0)),
        "500_1000": _wpct((valid_vals >= 500.0) & (valid_vals < 1000.0)),
        "1000_2000": _wpct((valid_vals >= 1000.0) & (valid_vals < 2000.0)),
        "2000_plus": _wpct(valid_vals >= 2000.0),
    }

    # Horn (1981) slope on decoded numerical DEM using local ground resolution
    slope_deg = terrain_metrics.compute_morphometry(elev_grid, px_res_m, px_res_m)["slope"]
    s_mask = inside_valid & np.isfinite(slope_deg)
    s_valid = slope_deg[s_mask]
    s_w = row_weights[s_mask]
    s_w_sum = float(np.sum(s_w))
    s_cnt = int(s_valid.size)
    slope_bins = {}
    if s_cnt > 0 and s_w_sum > 0:
        slope_bins = {
            "0_5": round(100.0 * float(np.sum(s_w[s_valid < 5.0])) / s_w_sum, 2),
            "5_15": round(100.0 * float(np.sum(s_w[(s_valid >= 5.0) & (s_valid < 15.0)])) / s_w_sum, 2),
            "15_25": round(100.0 * float(np.sum(s_w[(s_valid >= 15.0) & (s_valid < 25.0)])) / s_w_sum, 2),
            "25_35": round(100.0 * float(np.sum(s_w[(s_valid >= 25.0) & (s_valid < 35.0)])) / s_w_sum, 2),
            "35_plus": round(100.0 * float(np.sum(s_w[s_valid >= 35.0])) / s_w_sum, 2),
        }

    emin = float(np.min(valid_vals))
    emax = float(np.max(valid_vals))
    w_mean_elev = float(np.sum(valid_vals * valid_w) / valid_w_sum) if valid_w_sum > 0 else float(np.mean(valid_vals))
    w_mean_slope = float(np.sum(s_valid * s_w) / s_w_sum) if (s_cnt > 0 and s_w_sum > 0) else None
    return {
        "available": True,
        "elev_min_m": round(emin, 1),
        "elev_max_m": round(emax, 1),
        "elev_mean_m": round(w_mean_elev, 1),
        "elev_range_m": round(emax - emin, 1),
        "coverage_pct": coverage_pct,
        "valid_pixels": valid_px,
        "nodata_pixels": nodata_px,
        "sample_zoom": zoom,
        "pixel_resolution_m": px_res_m,
        "source_resolution": meta.get("source_resolution", "1 arc-second (~30 м)"),
        "elevation_bins_pct": e_bins,
        "slope_bins_pct": slope_bins,
        "slope_mean_deg": round(w_mean_slope, 2) if w_mean_slope is not None else None,
    }


def _zonal_worldcover(poly_wgs, wc_path: Path, area_km2: float) -> dict[str, Any] | None:
    if not wc_path.is_file():
        return None
    zoom = 11 if area_km2 <= 1500.0 else (10 if area_km2 <= 12000.0 else 9)
    poly_merc = shp_transform(_TO_MERC.transform, poly_wgs)
    minx, miny, maxx, maxy = poly_merc.bounds
    span = 2 * HALF / (1 << zoom)
    tx0 = max(0, int((minx + HALF) // span))
    tx1 = min((1 << zoom) - 1, int((maxx + HALF) // span))
    ty0 = max(0, int((HALF - maxy) // span))
    ty1 = min((1 << zoom) - 1, int((HALF - miny) // span))
    if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 120:
        zoom = max(6, zoom - 1)
        span = 2 * HALF / (1 << zoom)
        tx0 = max(0, int((minx + HALF) // span))
        tx1 = min((1 << zoom) - 1, int((maxx + HALF) // span))
        ty0 = max(0, int((HALF - maxy) // span))
        ty1 = min((1 << zoom) - 1, int((HALF - miny) // span))

    counts: dict[int, float] = {}
    total_w = 0.0
    valid_w = 0.0
    with closing(sqlite3.connect(f"{wc_path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        for ty in range(ty0, ty1 + 1):
            for tx in range(tx0, tx1 + 1):
                cov_tile = _rasterize_polygon_coverage(poly_merc, zoom, tx, ty)
                mask_tile = cov_tile > 0.0
                if not np.any(mask_tile):
                    continue
                north_m = HALF - ty * span
                px_m_step = span / 256.0
                row_y_m = north_m - (np.arange(256, dtype=np.float64) + 0.5) * px_m_step
                row_lat_rad = 2.0 * np.arctan(np.exp(row_y_m / 6378137.0)) - (np.pi / 2.0)
                tile_weights = np.broadcast_to((np.cos(row_lat_rad) ** 2)[:, None], (256, 256)) * cov_tile
                total_w += float(np.sum(tile_weights[mask_tile]))
                row = db.execute(
                    "SELECT tile_data FROM tiles WHERE year='2021' AND zoom_level=? AND tile_column=? AND tile_row=?",
                    (zoom, tx, ty),
                ).fetchone()
                if not row:
                    continue
                rgba = np.asarray(Image.open(io.BytesIO(row[0])).convert("RGBA"))
                sel = rgba[mask_tile]
                sel_w = tile_weights[mask_tile]
                alpha_ok = sel[:, 3] > 0
                sel = sel[alpha_ok]
                sel_w = sel_w[alpha_ok]
                if sel.size == 0:
                    continue
                rgb_packed = (sel[:, 0].astype(np.int32) << 16) | (sel[:, 1].astype(np.int32) << 8) | sel[:, 2].astype(np.int32)
                for packed in np.unique(rgb_packed).tolist():
                    rgb = ((packed >> 16) & 255, (packed >> 8) & 255, packed & 255)
                    code = _WC_RGB_TO_CODE.get(rgb)
                    if code is not None:
                        w_sum = float(np.sum(sel_w[rgb_packed == packed]))
                        counts[code] = counts.get(code, 0.0) + w_sum
                        valid_w += w_sum

    if total_w <= 0.0:
        return None
    classes = []
    for code, w_cnt in sorted(counts.items(), key=lambda x: -x[1]):
        share = round(100.0 * w_cnt / valid_w, 2) if valid_w > 0 else 0.0
        classes.append({
            "code": code,
            "name": _WC_NAMES.get(code, str(code)),
            "share_pct": share,
            "area_km2": round(area_km2 * (w_cnt / total_w), 3),
        })
    return {
        "available": True,
        "year": 2021,
        "sample_zoom": zoom,
        "source_resolution": "10 м (веб-тайлы z" + str(zoom) + ", nearest-neighbor)",
        "coverage_pct": round(100.0 * valid_w / total_w, 1),
        "classes": classes,
    }


def analyze_territory(
    region: str,
    geom_dict: dict[str, Any],
    region_bundle: dict[str, Any],
    wc_mbtiles_path: Path,
) -> dict[str, Any]:
    """Run full spatial intersection, settlement lookup, and zonal DEM/WorldCover analysis."""
    geom = validate_geometry(geom_dict)
    geom_aea = shp_transform(_TO_AEA.transform, geom)
    area_km2 = float(geom_aea.area) / 1_000_000.0
    if area_km2 > MAX_ANALYSIS_AREA_KM2:
        raise ValueError(f"Площадь области ({area_km2:.0f} км²) превышает предел анализа ({MAX_ANALYSIS_AREA_KM2:.0f} км²)")

    centroid_wgs = geom.centroid
    clat, clon = float(centroid_wgs.y), float(centroid_wgs.x)

    # Perimeter / length
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        ring = list(geom.geoms[0].exterior.coords) if geom.geom_type == "MultiPolygon" else list(geom.exterior.coords)
        _, perim_m = terrain_contours.geodesic_polygon_area_m2_and_perimeter_m([(p[1], p[0]) for p in ring])
        length_km = round(perim_m / 1000.0, 3)
    elif geom.geom_type in ("LineString", "MultiLineString"):
        pts = list(geom.coords) if geom.geom_type == "LineString" else list(geom.geoms[0].coords)
        length_km = round(terrain_contours.geodesic_polyline_length_m([(p[1], p[0]) for p in pts]) / 1000.0, 3)
    else:
        length_km = 0.0

    # Intersected municipalities (cached geometry/areas + bbox pre-filter)
    gminx, gminy, gmaxx, gmaxy = geom.bounds
    intersected_muni = []
    for feat, m_wgs, (mminx, mminy, mmax, mmaxy), m_km2 in _get_cached_municipalities(region, region_bundle):
        if mmax < gminx or mminx > gmaxx or mmaxy < gminy or mminy > gmaxy:
            continue
        if not geom.intersects(m_wgs):
            continue
        inter = geom.intersection(m_wgs)
        if inter.is_empty:
            continue
        inter_aea = shp_transform(_TO_AEA.transform, inter)
        inter_km2 = float(inter_aea.area) / 1_000_000.0
        if inter_km2 < 0.001 and geom.geom_type in ("Polygon", "MultiPolygon"):
            continue
        intersected_muni.append({
            "oktmo": feat.get("oktmo"),
            "name": feat.get("name"),
            "type": feat.get("type"),
            "intersection_area_km2": round(inter_km2, 3),
            "share_of_polygon_pct": round(100.0 * inter_km2 / area_km2, 1) if area_km2 > 0 else None,
            "share_of_municipality_pct": round(100.0 * inter_km2 / m_km2, 1) if m_km2 > 0 else None,
        })
    intersected_muni.sort(key=lambda x: -x["intersection_area_km2"])

    # Settlements inside & top-5 nearest (bbox pre-filter + fast squared-deg ranking for top 25 exact WGS84)
    settlements = load_settlements(region)
    inside_settlements = []
    cos_clat = math.cos(math.radians(clat))
    ranked: list[tuple[float, dict[str, Any]]] = []
    is_poly = geom.geom_type in ("Polygon", "MultiPolygon")
    for st in settlements:
        slon, slat = st["lon"], st["lat"]
        if is_poly and gminx <= slon <= gmaxx and gminy <= slat <= gmaxy:
            if geom.covers(Point(slon, slat)):
                inside_settlements.append(st)
        dlat = slat - clat
        dlon = (slon - clon) * cos_clat
        ranked.append((dlat * dlat + dlon * dlon, st))
    ranked.sort(key=lambda pair: pair[0])
    nearest_settlements = []
    for _, st in ranked[:25]:
        d, az, _ = terrain_contours.geodesic_distance_and_azimuth(clat, clon, st["lat"], st["lon"])
        nearest_settlements.append({**st, "distance_km": round(d / 1000.0, 2), "azimuth_deg": round(az, 1)})
    nearest_settlements.sort(key=lambda x: x["distance_km"])

    # Nearest administrative centers (cached per region)
    centers_list = region_bundle.get("centers") or _get_cached_centers(region)
    nearest_centers = []
    for c in centers_list:
        if c.get("lat") is None or c.get("lon") is None:
            continue
        d, az, _ = terrain_contours.geodesic_distance_and_azimuth(clat, clon, float(c["lat"]), float(c["lon"]))
        nearest_centers.append({
            "name": sanitize_text(c.get("name"), 100),
            "oktmo": str(c.get("municipality_oktmo") or ""),
            "lat": float(c["lat"]),
            "lon": float(c["lon"]),
            "distance_km": round(d / 1000.0, 2),
            "azimuth_deg": round(az, 1),
        })
    nearest_centers.sort(key=lambda x: x["distance_km"])

    terrain_zonal = None
    worldcover_zonal = None
    if geom.geom_type in ("Polygon", "MultiPolygon") and area_km2 > 0.001:
        terrain_zonal = _zonal_dem_and_slope(region, geom, area_km2)
        worldcover_zonal = _zonal_worldcover(geom, wc_mbtiles_path, area_km2)

    return {
        "region": region,
        "geometry_type": geom.geom_type,
        "centroid": {"lat": round(clat, 5), "lon": round(clon, 5)},
        "area_km2": round(area_km2, 3),
        "perimeter_or_length_km": length_km,
        "intersected_municipalities": intersected_muni,
        "settlements_inside_count": len(inside_settlements),
        "settlements_inside": inside_settlements[:100],
        "nearest_settlements": nearest_settlements[:5],
        "nearest_centers": nearest_centers[:5],
        "terrain": terrain_zonal,
        "worldcover": worldcover_zonal,
        "sources": [
            "Границы и населённые пункты: OpenStreetMap (ODbL 1.0)",
            "Рельеф и уклоны: Copernicus DEM GLO-30 Public (DSM, EGM2008)",
            "Земной покров: ESA WorldCover 2021 (10 м, CC BY 4.0)",
        ],
        "limitations": (
            "Площадь рассчитана в равновеликой проекции Альберса, расстояния и азимуты — по эллипсоиду WGS84. "
            "Copernicus GLO-30 является DSM (включает здания и растительность). Численность населения для "
            "произвольного полигона не экстраполируется из-за неравномерности расселения."
        ),
    }


def compare_municipalities(
    items: list[tuple[str, str]],
    bundles_by_region: dict[str, dict[str, Any]],
    lc_summary: dict[str, Any],
    terrain_stats: dict[str, Any],
) -> dict[str, Any]:
    """Compare 2 to 5 municipalities across Rostov Oblast and Krasnodar Krai."""
    if not (2 <= len(items) <= 5):
        raise ValueError("Выберите от 2 до 5 муниципальных образований для сравнения")
    records = []
    common_years: dict[str, set[str]] = {}
    for reg, oktmo in items:
        bundle = bundles_by_region.get(reg)
        if not bundle:
            raise ValueError(f"Регион {reg} не найден")
        t = bundle.get("territories", {}).get(oktmo)
        if not t:
            raise ValueError(f"Муниципалитет {oktmo} в регионе {reg} не найден")
        inds = t.get("indicators", {})
        meta_inds = (bundle.get("metadata") or {}).get("indicators", {})
        latest = {}
        for k, v in inds.items():
            series = (v or {}).get("series") or {}
            yrs = sorted([y for y, val in series.items() if val is not None])
            common_years.setdefault(k, set(yrs)).intersection_update(yrs)
            last_y = yrs[-1] if yrs else None
            latest[k] = {
                "value": series.get(last_y) if last_y else None,
                "year": last_y,
                "unit": (meta_inds.get(k) or {}).get("unit"),
                "name": (meta_inds.get(k) or {}).get("name", k),
            }
        lc_reg = (lc_summary.get("regions") or {}).get(reg, {}).get("territories", {}).get(oktmo, {})
        lc_2021 = (lc_reg.get("years") or {}).get("2021", {})
        tm = ((terrain_stats.get("regions") or {}).get(reg, {}).get("municipalities") or {}).get(oktmo)
        records.append({
            "region": reg,
            "oktmo": oktmo,
            "name": t.get("name"),
            "type": t.get("type"),
            "area_km2": t.get("area_km2"),
            "indicators": latest,
            "land_cover_2021": lc_2021.get("classes"),
            "terrain_morphometry": tm,
        })
    return {
        "count": len(records),
        "municipalities": records,
        "common_years": {k: sorted(v) for k, v in common_years.items()},
    }
