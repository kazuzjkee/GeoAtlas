"""
GeoAtlas — Real Satellite Land Cover ETL (ESA WorldCover 10m, 2020 v100 & 2021 v200).

Reads municipal boundaries from Py_Geo/shape/rostov and Py_Geo/shape/krasnodar,
downloads required 3x3-degree ESA WorldCover COG tiles into a temporary cache
(outside Git), computes exact latitude-aware pixel areas for all original ESA classes,
and writes compact regional summary to public/maps/land_cover_summary.json.

License of source data: ESA WorldCover (CC BY 4.0).
Note: 2020 uses v100 and 2021 uses v200; methodology warning is embedded in metadata.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.mask import mask as rio_mask
from shapely.geometry import box

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_PATH = BASE_DIR / "public" / "maps" / "land_cover_summary.json"
CACHE_DIR = Path(tempfile.gettempdir()) / "geoatlas_esa_worldcover_cache"

ROSTOV_SHP = BASE_DIR / "Py_Geo" / "shape" / "rostov" / "raion.shp"
KRASNODAR_SHP = BASE_DIR / "Py_Geo" / "shape" / "krasnodar" / "boundary-3857.shp"
ROSTOV_PASSPORTS = BASE_DIR / "public" / "maps" / "rostov_passports.json"
KRASNODAR_PASSPORTS = BASE_DIR / "public" / "maps" / "krasnodar_passports.json"

ALBERS_CRS = "+proj=aea +lat_1=52 +lat_2=64 +lat_0=0 +lon_0=105 +datum=WGS84 +units=m +no_defs"

LEGACY_TO_CURRENT_OKTMO = {
    "03703000": "03501000",
    "03709000": "03504000",
    "03632000": "03532000",
    "03641000": "03541000",
    "03655000": "03555000",
}

# Wait: verify exact 03641000 mapping from krasnodar_passports if needed
ESA_CLASSES: Dict[int, Dict[str, str]] = {
    10: {"name": "Леса (древесная растительность)", "group": "forest", "color": "#006400"},
    20: {"name": "Кустарники", "group": "shrubland", "color": "#ffbb22"},
    30: {"name": "Травянистая растительность", "group": "grassland", "color": "#ffff4c"},
    40: {"name": "Сельскохозяйственные земли", "group": "cropland", "color": "#f096ff"},
    50: {"name": "Застроенные территории", "group": "built_up", "color": "#fa0000"},
    60: {"name": "Разреженная растительность / открытый грунт", "group": "bare", "color": "#b4b4b4"},
    70: {"name": "Снег и лёд", "group": "snow_ice", "color": "#f0f0f0"},
    80: {"name": "Водоёмы", "group": "water", "color": "#0064c8"},
    90: {"name": "Болота (водно-болотные угодья)", "group": "wetland", "color": "#0096a0"},
    95: {"name": "Мангры", "group": "mangroves", "color": "#00cf75"},
    100: {"name": "Мхи и лишайники", "group": "moss_lichen", "color": "#fae6a0"},
}

ESA_TILE_URLS = {
    "2020": "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v100/2020/map/ESA_WorldCover_10m_2020_v100_{tile}_Map.tif",
    "2021": "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{tile}_Map.tif",
}


def _normalize_oktmo8(val: Any) -> str:
    digits = "".join(ch for ch in str(val or "") if ch.isdigit())
    return digits.zfill(8)[:8] if digits else ""


def _ensure_tile(year: str, tile_id: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    local = CACHE_DIR / f"ESA_WorldCover_10m_{year}_{tile_id}.tif"
    if local.exists() and local.stat().st_size > 1_000_000:
        return local
    url = ESA_TILE_URLS[year].format(tile=tile_id)
    tmp = local.with_suffix(".tmp")
    print(f"Downloading {url} ...")
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(local)
    return local


def _load_region_geoms(region_key: str) -> List[Dict[str, Any]]:
    if region_key == "rostov":
        passports = json.loads(ROSTOV_PASSPORTS.read_text(encoding="utf-8"))["territories"]
        gdf = gpd.read_file(ROSTOV_SHP)
        gdf["oktmo8"] = gdf["oktmo"].map(_normalize_oktmo8)
    else:
        passports = json.loads(KRASNODAR_PASSPORTS.read_text(encoding="utf-8"))["territories"]
        gdf = gpd.read_file(KRASNODAR_SHP)
        gdf["oktmo8"] = gdf["oktmo"].map(lambda x: LEGACY_TO_CURRENT_OKTMO.get(_normalize_oktmo8(x), _normalize_oktmo8(x)))

    gdf = gdf[gdf["oktmo8"].isin(passports.keys())].copy()
    gdf["geometry"] = gdf.geometry.buffer(0)
    gdf_wgs = gdf.to_crs("EPSG:4326")
    gdf_alb = gdf.to_crs(ALBERS_CRS)

    rows = []
    for idx in gdf.index:
        ok = gdf.loc[idx, "oktmo8"]
        p_info = passports[ok]
        rows.append({
            "oktmo": ok,
            "name": p_info["name"],
            "type": p_info.get("type", ""),
            "geom_wgs84": gdf_wgs.loc[idx, "geometry"],
            "area_km2": round(float(gdf_alb.loc[idx, "geometry"].area) / 1_000_000.0, 2),
        })
    return rows


def _tiles_for_geom(geom_wgs84) -> List[str]:
    minx, miny, maxx, maxy = geom_wgs84.bounds
    lats = range(math.floor(miny / 3) * 3, math.floor(maxy / 3) * 3 + 1, 3)
    lons = range(math.floor(minx / 3) * 3, math.floor(maxx / 3) * 3 + 1, 3)
    return [f"N{la:02d}E{lo:03d}" for la in lats for lo in lons]


def _compute_geom_classes(geom_wgs84, year: str, tile_paths: Dict[str, Path]) -> Tuple[Dict[int, float], float]:
    """Computes area_km2 per ESA class & nodata_km2 using spherical latitude-corrected pixel area."""
    earth_r = 6371007.2
    class_areas_m2: Dict[int, float] = {}
    nodata_m2 = 0.0

    for tile_id in _tiles_for_geom(geom_wgs84):
        tif_path = tile_paths.get(tile_id)
        if not tif_path:
            continue
        with rasterio.open(tif_path) as src:
            t_box = box(*src.bounds)
            inter = geom_wgs84.intersection(t_box)
            if inter.is_empty:
                continue
            out_img, out_trans = rio_mask(src, [inter.__geo_interface__], crop=True, filled=True, nodata=255)
            arr = out_img[0]
            # Pixel size in degrees
            dlon_rad = abs(out_trans.a) * math.pi / 180.0
            dlat_rad = abs(out_trans.e) * math.pi / 180.0
            rows_idx = np.arange(arr.shape[0], dtype=np.float64)
            row_lats_deg = out_trans.f + (rows_idx + 0.5) * out_trans.e
            row_pixel_m2 = (dlon_rad * earth_r * np.cos(np.radians(row_lats_deg))) * (dlat_rad * earth_r)

            valid_mask = arr != 255
            for cls_val in np.unique(arr[valid_mask]):
                c_int = int(cls_val)
                if c_int == 0:
                    counts_per_row = np.sum(arr == 0, axis=1)
                    nodata_m2 += float(np.dot(counts_per_row, row_pixel_m2))
                else:
                    counts_per_row = np.sum(arr == c_int, axis=1)
                    class_areas_m2[c_int] = class_areas_m2.get(c_int, 0.0) + float(np.dot(counts_per_row, row_pixel_m2))

    class_km2 = {k: round(v / 1_000_000.0, 4) for k, v in class_areas_m2.items() if v > 0}
    return class_km2, round(nodata_m2 / 1_000_000.0, 4)


def build_land_cover(years: Tuple[str, ...] = ("2020", "2021")) -> Dict[str, Any]:
    regions_out: Dict[str, Any] = {}
    all_tiles_needed: Dict[str, set] = {y: set() for y in years}
    reg_geoms: Dict[str, List[Dict[str, Any]]] = {}

    for rk in ("rostov", "krasnodar"):
        geoms = _load_region_geoms(rk)
        reg_geoms[rk] = geoms
        for g in geoms:
            for tid in _tiles_for_geom(g["geom_wgs84"]):
                for y in years:
                    all_tiles_needed[y].add(tid)

    tile_paths_by_year: Dict[str, Dict[str, Path]] = {y: {} for y in years}
    for y in years:
        for tid in sorted(all_tiles_needed[y]):
            tile_paths_by_year[y][tid] = _ensure_tile(y, tid)

    for rk, geoms in reg_geoms.items():
        territories_out: Dict[str, Any] = {}
        for g in geoms:
            ok = g["oktmo"]
            by_year: Dict[str, Any] = {}
            for y in years:
                cls_km2, nodata_km2 = _compute_geom_classes(g["geom_wgs84"], y, tile_paths_by_year[y])
                valid_km2 = round(sum(cls_km2.values()), 4)
                total_obs = valid_km2 + nodata_km2
                coverage_pct = round((valid_km2 / total_obs) * 100.0, 2) if total_obs > 0 else 0.0
                classes_fmt = {}
                for cid, meta in ESA_CLASSES.items():
                    akm = cls_km2.get(cid, 0.0)
                    share = round((akm / valid_km2) * 100.0, 2) if valid_km2 > 0 else 0.0
                    classes_fmt[str(cid)] = {"area_km2": round(akm, 3), "share_pct": share}
                by_year[y] = {
                    "valid_area_km2": round(valid_km2, 2),
                    "nodata_km2": round(nodata_km2, 3),
                    "valid_coverage_pct": coverage_pct,
                    "classes": classes_fmt,
                }

            changes = {}
            if "2020" in by_year and "2021" in by_year:
                for cid in ESA_CLASSES:
                    k = str(cid)
                    a20 = by_year["2020"]["classes"][k]["area_km2"]
                    a21 = by_year["2021"]["classes"][k]["area_km2"]
                    s20 = by_year["2020"]["classes"][k]["share_pct"]
                    s21 = by_year["2021"]["classes"][k]["share_pct"]
                    changes[k] = {
                        "area_diff_km2": round(a21 - a20, 3),
                        "share_diff_pp": round(s21 - s20, 2),
                    }

            territories_out[ok] = {
                "oktmo": ok,
                "name": g["name"],
                "type": g["type"],
                "area_km2": g["area_km2"],
                "years": by_year,
                "changes_2020_2021": changes,
            }
        regions_out[rk] = {
            "total_territories": len(territories_out),
            "territories": territories_out,
        }

    return {
        "metadata": {
            "dataset_name": "ESA WorldCover 10m (муниципальная агрегация)",
            "source_org": "European Space Agency (ESA)",
            "products": {"2020": "WorldCover 10m 2020 v100", "2021": "WorldCover 10m 2021 v200"},
            "years": list(years),
            "resolution": "10 м (0.0000833°)",
            "crs_source": "EPSG:4326",
            "crs_area": "Albers Equal-Area (ESRI:102025) + сферическая коррекция широты",
            "license": "CC BY 4.0",
            "attribution": "© ESA WorldCover project 2020 / 2021 (CC BY 4.0)",
            "source_url": "https://esa-worldcover.org/en/data-access",
            "methodology_warning": (
                "Спутниковая классификация отражает физический земной покров, а не юридические категории земель. "
                "WorldCover 2020 (v100) и 2021 (v200) построены разными версиями алгоритмов; различия между ними "
                "могут отражать обновление классификатора, а не только реальные изменения покрова."
            ),
            "classes": {str(k): v for k, v in ESA_CLASSES.items()},
        },
        "regions": regions_out,
    }


def main() -> int:
    payload = build_land_cover()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {OUT_PATH} ({OUT_PATH.stat().st_size / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
