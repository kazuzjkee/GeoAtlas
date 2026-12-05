"""Read optional, privately staged HydroSHEDS pilot resources.

No resource or distribution approval is implied by importing this module.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

from hydrology_core import compactness, downstream_chain, profile_summary, stream_density, upstream_closure

BASE = Path(__file__).resolve().parent
REGIONS = ("rostov", "krasnodar")


def resource_path() -> Path:
    root = Path(os.environ.get("GEOATLAS_HYDROLOGY_DIR", BASE / "geodata/hydrology"))
    return root / "hydro_local_v1.json.gz"


def enabled() -> bool:
    return os.environ.get("GEOATLAS_HYDROLOGY_ENABLED") == "1" and resource_path().is_file()


@lru_cache(maxsize=2)
def _read(path: str, size: int, mtime_ns: int) -> dict:
    resource = Path(path)
    manifest = resource.with_suffix(".manifest.json")
    if not manifest.is_file():
        raise FileNotFoundError("Hydrology manifest is absent")
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    if metadata["size_bytes"] != size:
        raise ValueError("Hydrology resource size differs from manifest")
    checksum = hashlib.sha256(resource.read_bytes()).hexdigest()
    if checksum != metadata["sha256"]:
        raise ValueError("Hydrology resource checksum differs from manifest")
    with gzip.open(resource, "rt", encoding="utf-8") as source:
        result = json.load(source)
    if result.get("version") != metadata["version"] or result.get("public_distribution") is not False:
        raise ValueError("Unsupported hydrology resource")
    return result


def load() -> dict:
    if not enabled():
        raise FileNotFoundError("Гидрологический ресурс недоступен: требуется проверка лицензии и установка оператором")
    path = resource_path()
    stat = path.stat()
    return _read(str(path), stat.st_size, stat.st_mtime_ns)


@lru_cache(maxsize=2)
def _river_index(path: str, size: int, mtime_ns: int):
    from shapely.geometry import shape
    from shapely.strtree import STRtree
    data = _read(path, size, mtime_ns)
    identifiers = list(data["rivers"])
    geometries = [shape(data["rivers"][identifier]["geometry"]) for identifier in identifiers]
    return identifiers, geometries, STRtree(geometries)


def catalog() -> dict:
    if not enabled():
        return {"available": False, "regions": {region: {"available": False} for region in REGIONS},
                "reason": "Ресурс HydroSHEDS не опубликован до проверки условий распространения"}
    data = load()
    return {"available": True, "version": data["version"], "source": data["source"],
            "regions": {region: {"available": True, "basin_count": len(info["basin_ids"]),
                                 "river_reach_count": len(info["river_ids"])}
                        for region, info in data["regions"].items()}}


def region_layer(region: str, kind: str) -> dict:
    if region not in REGIONS or kind not in ("basins", "rivers"):
        raise ValueError("Недоступный регион или слой")
    data = load()
    ids = data["regions"][region]["basin_ids" if kind == "basins" else "river_ids"]
    features = []
    for identifier in ids:
        record = data[kind][str(identifier)]
        properties = {key: value for key, value in record.items() if key != "geometry"}
        features.append({"type": "Feature", "id": identifier,
                         "geometry": record["geometry"], "properties": properties})
    return {"type": "FeatureCollection", "features": features}


def basin(region: str, identifier: int, *, include_geometry: bool = False) -> dict:
    if region not in REGIONS:
        raise ValueError("Недоступный регион")
    data = load()
    if identifier not in data["regions"][region]["basin_ids"]:
        raise KeyError("Бассейн не пересекает выбранный регион")
    from pyproj import Geod
    from shapely.geometry import shape, mapping
    from shapely.ops import unary_union

    next_down = {int(key): int(value["next_down"]) for key, value in data["basins"].items()}
    upstream_ids = upstream_closure({identifier}, next_down, limit=10_000)
    upstream_records = [data["basins"][str(item)] for item in upstream_ids]
    geometry = unary_union([shape(record["geometry"]) for record in upstream_records])
    geod = Geod(ellps="WGS84")
    area_m2, perimeter_m = geod.geometry_area_perimeter(geometry)
    area_km2, perimeter_km = abs(area_m2) / 1_000_000, perimeter_m / 1000
    resource = resource_path()
    stat = resource.stat()
    identifiers, lines, tree = _river_index(str(resource), stat.st_size, stat.st_mtime_ns)
    river_length_km = 0.0
    included_reaches = 0
    for index in tree.query(geometry):
        part = lines[int(index)].intersection(geometry)
        if not part.is_empty:
            length = geod.geometry_length(part) / 1000
            if length > 0:
                river_length_km += length
                included_reaches += 1
    unit = data["basins"][str(identifier)]
    direct_upstream_ids = sorted(
        int(k) for k, v in data["basins"].items() if int(v["next_down"]) == identifier
    )
    region_basin_set = set(data["regions"][region]["basin_ids"])
    next_down_id = int(unit["next_down"])
    result = {"region": region, "id": identifier, "pfaf_id": unit["pfaf_id"],
              "main_bas": int(unit["main_bas"]),
              "next_down": next_down_id,
              "next_down_in_region": next_down_id in region_basin_set,
              "upstream_direct_ids": direct_upstream_ids,
              "subbasin_area_km2_source": unit["sub_area_km2_source"],
              "upstream_area_km2_source": unit["up_area_km2_source"],
              "geometry_area_km2": area_km2, "geometry_perimeter_km": perimeter_km,
              "compactness_gravelius": compactness(perimeter_km, area_km2),
              "upstream_subbasin_count": len(upstream_ids),
              "coverage": "Полное вышележащее замыкание уровня 6 внутри европейского набора HydroBASINS; не административная обрезка",
              "source_resolution": data["source"]["source_resolution"],
              "river_length_km": river_length_km,
              "river_density_km_per_km2": stream_density(river_length_km, area_km2),
              "river_reaches_intersecting": included_reaches,
              "river_density_method": "Геодезическая длина HydroRIVERS v1.0 внутри полного водосбора / площадь HydroBASINS уровня 6; сеть ≥10 км² или модельный расход ≥0,1 м³/с"}
    if include_geometry:
        result["geometry"] = mapping(geometry)
    return result


def river(region: str, identifier: int, *, include_geometry: bool = False) -> dict:
    if region not in REGIONS:
        raise ValueError("Недоступный регион")
    data = load()
    if identifier not in data["regions"][region]["river_ids"]:
        raise KeyError("Участок реки не пересекает выбранный регион")
    record = data["rivers"][str(identifier)]
    links = {int(key): int(value["next_down"]) for key, value in data["rivers"].items()}
    downstream = downstream_chain(identifier, links)
    upstream = upstream_closure({identifier}, links, limit=50_000)
    result = {"region": region, "id": identifier, "next_down": record["next_down"],
              "main_riv": record["main_riv"], "strahler_order_source": record["strahler_order_source"],
              "reach_length_km_source": record["length_km_source"],
              "downstream_reach_count": len(downstream), "upstream_reach_count": len(upstream),
              "downstream_length_km_source": sum(data["rivers"][str(item)]["length_km_source"] for item in downstream),
              "upstream_length_km_source": sum(data["rivers"][str(item)]["length_km_source"] for item in upstream),
              "source_resolution": data["source"]["source_resolution"]}
    if include_geometry:
        result["geometry"] = record["geometry"]
        chain_coords = [
            data["rivers"][str(rid)]["geometry"]["coordinates"]
            for rid in downstream[:30]
            if data["rivers"].get(str(rid), {}).get("geometry", {}).get("type") == "LineString"
        ]
        result["downstream_geometry"] = {"type": "MultiLineString", "coordinates": chain_coords}
    return result


def river_profile(region: str, identifier: int) -> dict:
    """Sample the connected downstream river polyline against the available *web* DSM."""
    import terrain

    river(region, identifier)
    metadata = terrain.metadata(region)
    if metadata is None:
        raise FileNotFoundError("Региональный DEM для профиля недоступен")
    data = load()
    records = data["rivers"]
    links = {int(key): int(value["next_down"]) for key, value in records.items()}
    chain = downstream_chain(identifier, links)[:30]
    vertices: list[tuple[float, float]] = []
    used: list[int] = []
    length = 0.0
    for reach_id in chain:
        coordinates = records[str(reach_id)]["geometry"]["coordinates"]
        if len(coordinates) < 2:
            break
        if vertices:
            gap = terrain.distance_m(vertices[-1][1], vertices[-1][0], coordinates[0][1], coordinates[0][0])
            if gap > 1:
                break
        for lon, lat in coordinates[1:] if vertices else coordinates:
            if vertices:
                length += terrain.distance_m(vertices[-1][1], vertices[-1][0], lat, lon)
            vertices.append((lon, lat))
        used.append(reach_id)
        if length >= 50_000:
            break
    if len(vertices) < 2 or length <= 0:
        raise ValueError("Недостаточно связных координат для профиля")
    # Arc-length interpolation follows the source's upstream-to-downstream vertex order.
    cumulative = [0.0]
    for first, second in zip(vertices, vertices[1:]):
        cumulative.append(cumulative[-1] + terrain.distance_m(first[1], first[0], second[1], second[0]))
    count = min(256, max(2, int(length / max(terrain.ground_resolution(vertices[0][1], metadata["maxzoom"]), 1)) + 1))
    samples = []
    cursor = 0
    for index in range(count):
        distance = cumulative[-1] * index / (count - 1)
        while cursor + 1 < len(cumulative) - 1 and cumulative[cursor + 1] < distance:
            cursor += 1
        span = cumulative[cursor + 1] - cumulative[cursor]
        fraction = (distance - cumulative[cursor]) / span if span else 0
        a, b = vertices[cursor], vertices[cursor + 1]
        lon, lat = a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction
        samples.append({"distance_m": round(distance, 1), "lon": round(lon, 6), "lat": round(lat, 6),
                        "elevation_m": terrain.point(region, lat, lon, metadata["maxzoom"])})
    return {"region": region, "start_reach_id": identifier, "reach_ids": used,
            "samples": samples, **profile_summary(samples),
            "source": "HydroRIVERS v1.0 line; Copernicus DEM GLO-30 DSM web tile",
            "source_river_resolution": data["source"]["source_resolution"],
            "dem_web_maxzoom": metadata["maxzoom"],
            "dem_web_pixel_m_at_start": round(terrain.ground_resolution(vertices[0][1], metadata["maxzoom"]), 1),
            "limitation": "Высота поверхности DSM, не отметка дна; профиль ограничен 30 участками и приблизительно 50 км; NoData сохранены"}


def basin_context(region: str, identifier: int, bundle: dict, worldcover_path: Path) -> dict:
    """Intersect the *full* watershed with current municipalities and local web rasters."""
    from pyproj import Geod
    from shapely.geometry import shape
    from shapely.ops import unary_union

    import lab_engine

    result = basin(region, identifier, include_geometry=True)
    full = shape(result["geometry"])
    municipalities = []
    geometry_by_oktmo = []
    geod = Geod(ellps="WGS84")
    for item in bundle.get("features", []):
        if not item.get("oktmo") or not item.get("geojson"):
            continue
        municipal = shape(item["geojson"])
        if not full.intersects(municipal):
            continue
        clipped = full.intersection(municipal)
        if clipped.is_empty:
            continue
        area = abs(geod.geometry_area_perimeter(clipped)[0]) / 1_000_000
        if area < .001:
            continue
        municipal_area = abs(geod.geometry_area_perimeter(municipal)[0]) / 1_000_000
        municipalities.append({"oktmo": item["oktmo"], "name": item["name"],
                               "intersection_area_km2": round(area, 3),
                               "share_of_municipality_pct": round(100 * area / municipal_area, 2) if municipal_area else None})
        geometry_by_oktmo.append(clipped)
    region_part = unary_union(geometry_by_oktmo) if geometry_by_oktmo else None
    part_area = abs(geod.geometry_area_perimeter(region_part)[0]) / 1_000_000 if region_part else 0.0
    municipalities.sort(key=lambda item: -item["intersection_area_km2"])
    result.pop("geometry")
    result["region_intersection_km2"] = round(part_area, 3)
    result["region_intersection_share_pct"] = round(100 * part_area / result["geometry_area_km2"], 2) if result["geometry_area_km2"] else None
    result["municipalities"] = municipalities
    result["dem"] = None
    result["worldcover"] = None
    result["local_raster_limitation"] = "Растровый анализ относится только к части водосбора в выбранном регионе"
    if region_part and .001 < part_area <= 50_000:
        result["dem"] = lab_engine._zonal_dem_and_slope(region, region_part, part_area)
        result["worldcover"] = lab_engine._zonal_worldcover(region_part, worldcover_path, part_area)
    elif part_area > 50_000:
        result["local_raster_limitation"] += "; площадь превышает лимит 50 000 км², показатели не рассчитаны"
    return result


def basin_water_index(region: str, identifier: int, period: str, index_name: str,
                      threshold: float = 0.0, compare_period: str | None = None) -> dict:
    """Threshold estimate inside the actual Sentinel pilot and selected full basin."""
    import numpy as np
    import shapely
    from pyproj import Transformer
    from shapely.geometry import shape

    import sentinel_runtime as sentinel

    if index_name not in ("ndwi", "mndwi") or not -1 <= threshold <= 1:
        raise ValueError("Некорректный водный индекс или порог")
    watershed = basin(region, identifier, include_geometry=True)
    info, arrays = sentinel.load(region, period)
    grid = info["grid"]
    to_grid = Transformer.from_crs(4326, grid["crs"], always_xy=True)
    projected = shapely.transform(
        shape(watershed["geometry"]),
        lambda coords: np.column_stack(to_grid.transform(coords[:, 0], coords[:, 1])),
    )
    summary = sentinel.polygon_threshold_stats(projected, arrays, index_name, grid, threshold)
    result = {"region": region, "basin_id": identifier, "index": index_name, "period": period,
              "date": info["date"], "scene_id": info["scene_id"], "threshold": threshold,
              "pilot_only": True, "pixel_size_m": grid["pixel_size_m"],
              "pilot_area_km2": summary["total_area_m2"] / 1_000_000,
              "valid_area_km2": summary["valid_area_m2"] / 1_000_000,
              "valid_coverage_pct": summary["coverage_pct"],
              "above_threshold_area_km2": summary["above_threshold_area_m2"] / 1_000_000,
              "above_threshold_pct_of_valid": summary["above_threshold_pct_of_valid"],
              "basin_area_km2": watershed["geometry_area_km2"],
              "pilot_share_of_basin_pct": 100 * summary["total_area_m2"] / (watershed["geometry_area_km2"] * 1_000_000),
              "limitation": "Пороговая оценка индекса на пилотных 20-метровых пикселях, не измеренная площадь воды всего бассейна"}
    if compare_period:
        other_info, other_arrays = sentinel.load(region, compare_period)
        if other_info["grid"] != grid:
            raise ValueError("Несовместимые сетки Sentinel")
        other = sentinel.polygon_threshold_stats(projected, other_arrays, index_name, grid, threshold)
        weights = sentinel._polygon_weights(projected, arrays, grid)
        jointly_valid = (np.isfinite(arrays[index_name]) & np.isfinite(other_arrays[index_name]) &
                         (weights > 0) & arrays["region_mask"].astype(bool) & other_arrays["region_mask"].astype(bool))
        result["comparison"] = {"period": compare_period, "date": other_info["date"],
                                "scene_id": other_info["scene_id"],
                                "valid_area_km2": other["valid_area_m2"] / 1_000_000,
                                "above_threshold_area_km2": other["above_threshold_area_m2"] / 1_000_000,
                                "joint_valid_area_km2": float(weights[jointly_valid].sum(dtype=np.float64) * grid["pixel_size_m"] ** 2 / 1_000_000)}
    return result


def canonical_project_state(region: str, value: dict) -> dict:
    """Recompute numeric research snapshot server-side before Education can copy it."""
    if not isinstance(value, dict) or value.get("version") != 1 or type(value.get("basin_id")) is not int:
        raise ValueError("Некорректное гидрологическое исследование")
    basin_id = value["basin_id"]
    basin_value = basin(region, basin_id)
    snapshot = {"version": 1, "region": region, "basin_id": basin_id,
                "basin": basin_value, "source_version": load()["version"]}
    reach_id = value.get("river_id")
    if reach_id is not None:
        if type(reach_id) is not int:
            raise ValueError("Некорректный участок реки")
        snapshot["river_id"] = reach_id
        snapshot["river"] = river(region, reach_id)
    request = value.get("water_index")
    if request is not None:
        if not isinstance(request, dict) or request.get("period") not in ("spring", "summer", "autumn") or request.get("index") not in ("ndwi", "mndwi"):
            raise ValueError("Некорректный запрос водного индекса")
        threshold = request.get("threshold", 0)
        if type(threshold) not in (int, float):
            raise ValueError("Некорректный порог индекса")
        snapshot["water_index"] = basin_water_index(region, basin_id, request["period"], request["index"], float(threshold))
    return snapshot


def intersect_basin(region: str, identifier: int, geometry: dict) -> dict:
    """Area intersection with a validated user polygon; no guessed basin delineation."""
    from pyproj import Geod
    from shapely.geometry import shape

    import lab_engine

    user = lab_engine.validate_geometry(geometry)
    if user.geom_type not in ("Polygon", "MultiPolygon"):
        raise ValueError("Для пересечения требуется полигон")
    value = basin(region, identifier, include_geometry=True)
    watershed = shape(value["geometry"])
    clipped = user.intersection(watershed)
    geod = Geod(ellps="WGS84")
    user_area = abs(geod.geometry_area_perimeter(user)[0]) / 1_000_000
    overlap = abs(geod.geometry_area_perimeter(clipped)[0]) / 1_000_000 if not clipped.is_empty else 0.0
    return {"region": region, "basin_id": identifier, "user_polygon_area_km2": user_area,
            "intersection_area_km2": overlap,
            "share_of_user_polygon_pct": 100 * overlap / user_area if user_area else None,
            "share_of_complete_basin_pct": 100 * overlap / value["geometry_area_km2"] if value["geometry_area_km2"] else None,
            "method": "Геодезическая площадь WGS84 пересечения пользовательского полигона с полным HydroBASINS уровня 6"}


def municipality_hydrology(region: str, feature: dict, land_cover: dict | None) -> dict | None:
    """Municipal share of source basins and rivers, keyed by the existing OKTMO feature."""
    if not enabled() or region not in REGIONS or not feature or not feature.get("geojson"):
        return None
    from pyproj import Geod
    from shapely.geometry import shape
    from shapely.ops import unary_union

    data = load()
    municipal = shape(feature["geojson"])
    geod = Geod(ellps="WGS84")
    area_km2 = abs(geod.geometry_area_perimeter(municipal)[0]) / 1_000_000
    covered_parts = []
    basins = []
    for identifier in data["regions"][region]["basin_ids"]:
        polygon = shape(data["basins"][str(identifier)]["geometry"])
        if not polygon.intersects(municipal):
            continue
        part = polygon.intersection(municipal)
        part_area = abs(geod.geometry_area_perimeter(part)[0]) / 1_000_000 if not part.is_empty else 0
        if part_area < .001:
            continue
        covered_parts.append(part)
        basins.append({"hybas_id": identifier, "pfaf_id": data["basins"][str(identifier)]["pfaf_id"],
                       "area_km2": round(part_area, 3),
                       "share_of_municipality_pct": round(100 * part_area / area_km2, 2) if area_km2 else None})
    covered = unary_union(covered_parts) if covered_parts else None
    covered_area = abs(geod.geometry_area_perimeter(covered)[0]) / 1_000_000 if covered else 0
    resource = resource_path()
    stat = resource.stat()
    _, lines, tree = _river_index(str(resource), stat.st_size, stat.st_mtime_ns)
    length_km = 0.0
    for index in tree.query(municipal):
        part = lines[int(index)].intersection(municipal)
        if not part.is_empty:
            length_km += geod.geometry_length(part) / 1000
    water = (((land_cover or {}).get("years") or {}).get("2021") or {}).get("classes", {}).get("80")
    return {"oktmo": feature.get("oktmo"), "source_version": data["version"],
            "municipal_area_km2": area_km2, "basin_coverage_pct": round(100 * covered_area / area_km2, 2) if area_km2 else None,
            "basins": sorted(basins, key=lambda item: -item["area_km2"]),
            "river_length_km": round(length_km, 3),
            "river_density_km_per_km2": stream_density(length_km, area_km2),
            "watercover_2021_area_km2": water.get("area_km2") if water else None,
            "watercover_2021_share_pct": water.get("share_pct") if water else None,
            "method": "Длины HydroRIVERS v1.0 внутри МО / площадь МО; бассейны HydroBASINS уровня 6; вода — отдельный муниципальный агрегат ESA WorldCover 2021",
            "limitation": "Геометрия сети ~15″; доли бассейнов относятся к МО, не к полному водосбору; класс воды WorldCover и сеть имеют разные источники и разрешение"}
