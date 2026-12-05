"""Read-only access to independently installed, hash-checked Sentinel pilot assets."""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
from pyproj import Transformer

from sentinel_core import INDEX_BANDS, paired_difference, render_png, summarize

BASE = Path(__file__).resolve().parent
MANIFEST = json.loads((BASE / "scripts" / "sentinel_manifest.json").read_text(encoding="utf-8"))


def asset_dir() -> Path:
    return Path(os.environ.get("GEOATLAS_SENTINEL_DIR") or
                Path(os.environ.get("GEOATLAS_DATA_DIR", BASE / "data")) / "sentinel").resolve()


def entry(region: str, period: str) -> dict[str, Any]:
    try:
        return MANIFEST["regions"][region][period]
    except KeyError as exc:
        raise ValueError("Недоступный регион или период") from exc


def available(region: str, period: str) -> bool:
    info = entry(region, period)
    path = asset_dir() / info["filename"]
    return (path.is_file() and path.stat().st_size == info["size_bytes"] and
            _hash_matches(str(path), path.stat().st_mtime_ns, info["sha256"]))


@lru_cache(maxsize=12)
def _hash_matches(path_text: str, mtime_ns: int, expected: str) -> bool:
    digest = hashlib.sha256()
    with Path(path_text).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == expected


@lru_cache(maxsize=6)
def _load_verified(path_text: str, expected_hash: str) -> dict[str, np.ndarray]:
    path = Path(path_text)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected_hash:
        raise ValueError("Контрольная сумма спутникового ресурса не совпала")
    with np.load(path, allow_pickle=False) as content:
        arrays = {name: content[name] for name in content.files}
    if arrays["region_mask"].shape != arrays["ndvi"].shape:
        raise ValueError("Некорректная сетка спутникового ресурса")
    return arrays


def load(region: str, period: str) -> tuple[dict, dict[str, np.ndarray]]:
    info = entry(region, period)
    path = asset_dir() / info["filename"]
    if not available(region, period):
        raise FileNotFoundError("Спутниковые данные этого периода отсутствуют или не прошли SHA-256")
    try:
        return info, _load_verified(str(path), info["sha256"])
    except (ValueError, KeyError, OSError) as exc:
        raise FileNotFoundError("Численный спутниковый ресурс повреждён") from exc


def point(region: str, period: str, index_name: str, lon: float, lat: float) -> dict:
    if index_name not in INDEX_BANDS or not np.isfinite(lon) or not np.isfinite(lat) or not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("Некорректный индекс или координаты")
    info, arrays = load(region, period)
    grid = info["grid"]
    x, y = Transformer.from_crs("EPSG:4326", grid["crs"], always_xy=True).transform(lon, lat)
    a, _, c, _, e, f = grid["transform"]
    col, row = int((x - c) // a), int((y - f) // e)
    result = {"region": region, "period": period, "index": index_name,
              "date": info["date"], "value": None, "status": "NoData",
              "pixel_size_m": grid["pixel_size_m"]}
    if 0 <= row < grid["height"] and 0 <= col < grid["width"] and arrays["region_mask"][row, col]:
        value = arrays[index_name][row, col]
        if np.isfinite(value):
            result.update(value=float(value), status="valid")
    return result


def image(region: str, period: str, mode: str) -> bytes:
    _, arrays = load(region, period)
    return render_png(arrays, mode)


def difference(region: str, first: str, second: str, index_name: str) -> tuple[bytes, dict]:
    if index_name not in INDEX_BANDS:
        raise ValueError("Некорректный индекс")
    info_a, arrays_a = load(region, first)
    info_b, arrays_b = load(region, second)
    if info_a["grid"] != info_b["grid"]:
        raise ValueError("Наблюдения имеют разные географические сетки")
    common_region = arrays_a["region_mask"].astype(bool) & arrays_b["region_mask"].astype(bool)
    values, joint = paired_difference(np.where(common_region, arrays_a[index_name], np.nan),
                                      np.where(common_region, arrays_b[index_name], np.nan))
    payload = {f"difference:{index_name}": values, "region_mask": arrays_a["region_mask"]}
    metadata = {"first_date": info_a["date"], "second_date": info_b["date"],
                "joint_valid_pixels": joint, "joint_valid_area_km2": joint *
                info_a["grid"]["pixel_size_m"] ** 2 / 1_000_000,
                "pilot_area_km2": float(arrays_a["region_mask"].sum() *
                                        info_a["grid"]["pixel_size_m"] ** 2 / 1_000_000)}
    return render_png(payload, f"difference:{index_name}"), metadata


def municipality(region: str, period: str, index_name: str, oktmo: str,
                 bundle: dict) -> dict:
    from shapely.geometry import shape
    from shapely.ops import transform as transform_shape
    from shapely import contains_xy

    if index_name not in INDEX_BANDS or oktmo not in bundle["territories"]:
        raise ValueError("Некорректный индекс или ОКТМО")
    info, arrays = load(region, period)
    feature = next((item for item in bundle["features"] if item["oktmo"] == oktmo and item["geojson"]), None)
    if feature is None:
        raise ValueError("Геометрия муниципалитета недоступна")
    grid = info["grid"]
    polygon = transform_shape(Transformer.from_crs("EPSG:4326", grid["crs"], always_xy=True).transform,
                              shape(feature["geojson"]))
    stats = _polygon_stats(polygon, arrays, index_name, grid)
    return {"region": region, "period": period, "index": index_name, "oktmo": oktmo,
            "municipality": bundle["territories"][oktmo]["name"], "date": info["date"],
            "pixel_size_m": grid["pixel_size_m"], "pilot_only": True, **stats}


def _polygon_weights(polygon, arrays: dict[str, np.ndarray], grid: dict) -> np.ndarray:
    from shapely import contains_xy

    a, _, c, _, e, f = grid["transform"]
    rows, cols = np.indices((grid["height"], grid["width"]))
    # Four subpixels approximate boundary-pixel area; no whole-MO extrapolation.
    weights = np.zeros(rows.shape, dtype=np.float32)
    for dx in (.25, .75):
        for dy in (.25, .75):
            weights += contains_xy(polygon, c + (cols + dx) * a, f + (rows + dy) * e).astype(np.float32) / 4
    weights *= arrays["region_mask"]
    return weights


def _polygon_stats(polygon, arrays: dict[str, np.ndarray], index_name: str, grid: dict) -> dict:
    return summarize(arrays[index_name], grid["pixel_size_m"] ** 2,
                     _polygon_weights(polygon, arrays, grid))


def polygon_threshold_stats(polygon, arrays: dict[str, np.ndarray], index_name: str,
                            grid: dict, threshold: float) -> dict:
    """Area above a user-selected water-index threshold, only on valid pilot pixels."""
    if index_name not in ("ndwi", "mndwi") or not np.isfinite(threshold) or not -1 <= threshold <= 1:
        raise ValueError("Некорректный водный индекс или порог")
    weights = _polygon_weights(polygon, arrays, grid)
    values = arrays[index_name]
    summary = summarize(values, grid["pixel_size_m"] ** 2, weights)
    matched = np.isfinite(values) & (weights > 0) & (values > threshold)
    matched_area = float(np.sum(weights[matched], dtype=np.float64) * grid["pixel_size_m"] ** 2)
    return {**summary, "threshold": threshold, "above_threshold_area_m2": matched_area,
            "above_threshold_pct_of_valid":
                100 * matched_area / summary["valid_area_m2"] if summary["valid_area_m2"] else None}


def polygon(region: str, period: str, index_name: str, geometry: dict) -> dict:
    """Small user polygon, numerical raster only; no inference outside the pilot."""
    from shapely.geometry import shape
    from shapely.ops import transform as transform_shape

    if index_name not in INDEX_BANDS or not isinstance(geometry, dict):
        raise ValueError("Некорректный индекс или полигон")
    if geometry.get("type") not in {"Polygon", "MultiPolygon"}:
        raise ValueError("Требуется полигон")
    try:
        source = shape(geometry)
    except Exception as exc:
        raise ValueError("Некорректные координаты полигона") from exc
    if source.is_empty or not source.is_valid:
        raise ValueError("Некорректная геометрия полигона")
    if source.bounds[0] < -180 or source.bounds[2] > 180 or source.bounds[1] < -90 or source.bounds[3] > 90:
        raise ValueError("Координаты вне допустимого диапазона")
    info, arrays = load(region, period)
    grid = info["grid"]
    projected = transform_shape(Transformer.from_crs("EPSG:4326", grid["crs"], always_xy=True).transform, source)
    if projected.area > 25_000_000:
        raise ValueError("Площадь полигона превышает 25 км²")
    stats = _polygon_stats(projected, arrays, index_name, grid)
    return {"region": region, "period": period, "index": index_name, "date": info["date"],
            "scene_id": info["scene_id"], "manifest_version": MANIFEST["version"],
            "pixel_size_m": grid["pixel_size_m"], "pilot_only": True, **stats}
