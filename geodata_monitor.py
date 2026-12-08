"""
GeoAtlas — Data Freshness & Quality Monitor.

Centralized registry, local integrity/statistical validation, and lightweight
remote metadata freshness checks without downloading large archives.
"""
from __future__ import annotations

import hashlib
import gzip
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _import_geopandas():
    """Lazy import of geopandas so module load never crashes if numpy/gdal ABI fails."""
    try:
        import geopandas as gpd  # type: ignore
        return gpd, None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"

BASE_DIR = Path(__file__).resolve().parent

DATA_REGISTRY: List[Dict[str, Any]] = [
    {
        "id": "rostov_passports",
        "name": "Муниципальные паспорта Ростовской области",
        "kind": "passport_json",
        "region": "Ростовская область",
        "region_key": "rostov",
        "local_path": "public/maps/rostov_passports.json",
        "geometry_ref": "Py_Geo/shape/rostov/raion.shp",
        "runtime_geometry_ref": "public/maps/rostov_meta.json",
        "expected_territories": 55,
        "source": "БД ПМО Росстата / «Если быть точным»",
        "source_url": "https://tochno.st/datasets/bdmo",
        "owner_org": "Росстат; обработка: «Если быть точным»",
        "license": "CC BY 4.0",
        "attribution": "«Муниципальная статистика России с 2005 года» // Росстат; обработка: «Если быть точным», 2024",
        "declared_version": "v20260928",
        "published_at": "2026-09-28",
        "last_downloaded_at": "2026-11-28",
        "remote_check_type": "tochno_bdmo",
    },
    {
        "id": "krasnodar_passports",
        "name": "Муниципальные паспорта Краснодарского края",
        "kind": "passport_json",
        "region": "Краснодарский край",
        "region_key": "krasnodar",
        "local_path": "public/maps/krasnodar_passports.json",
        "geometry_ref": "Py_Geo/shape/krasnodar/boundary-3857.shp",
        "runtime_geometry_ref": "public/maps/krasnodar_meta.json",
        "reform_oktmo_aliases": {
            "городской округ Анапа": "03501000",
        },
        "legacy_oktmo_map": {
            "03703000": "03501000",
            "03709000": "03504000",
            "03632000": "03532000",
            "03641000": "03541000",
            "03655000": "03555000",
        },
        "expected_territories": 44,
        "source": "БД ПМО Росстата / «Если быть точным»",
        "source_url": "https://tochno.st/datasets/bdmo",
        "owner_org": "Росстат; обработка: «Если быть точным»",
        "license": "CC BY 4.0",
        "attribution": "«Муниципальная статистика России с 2005 года» // Росстат; обработка: «Если быть точным», 2024",
        "declared_version": "v20260928",
        "published_at": "2026-09-28",
        "last_downloaded_at": "2026-11-28",
        "remote_check_type": "tochno_bdmo",
    },
    {
        "id": "rostov_boundaries",
        "name": "Границы муниципальных образований Ростовской области",
        "kind": "shapefile",
        "region": "Ростовская область",
        "local_path": "Py_Geo/shape/rostov/raion.shp",
        "expected_territories": 55,
        "require_oktmo": True,
        "source": "OpenStreetMap",
        "source_url": "https://www.openstreetmap.org/",
        "owner_org": "Сообщество OpenStreetMap",
        "license": "ODbL 1.0",
        "attribution": "© OpenStreetMap contributors",
        "declared_version": "osm-local-2026",
        "published_at": None,
        "last_downloaded_at": "2026-11-28",
        "remote_check_type": "static_local",
    },
    {
        "id": "rostov_hydrography",
        "name": "Гидрографическая сеть Ростовской области",
        "kind": "shapefile",
        "region": "Ростовская область",
        "local_path": "Py_Geo/shape/rostov/water-line.shp",
        "expected_territories": None,
        "require_oktmo": False,
        "source": "OpenStreetMap",
        "source_url": "https://www.openstreetmap.org/",
        "owner_org": "Сообщество OpenStreetMap",
        "license": "ODbL 1.0",
        "attribution": "© OpenStreetMap contributors",
        "declared_version": "osm-local-2026",
        "published_at": None,
        "last_downloaded_at": "2026-11-28",
        "remote_check_type": "static_local",
    },
    {
        "id": "krasnodar_boundaries",
        "name": "Границы муниципальных образований Краснодарского края",
        "kind": "shapefile",
        "region": "Краснодарский край",
        "local_path": "Py_Geo/shape/krasnodar/boundary-3857.shp",
        "expected_territories": 44,
        "require_oktmo": True,
        "source": "OpenStreetMap",
        "source_url": "https://www.openstreetmap.org/",
        "owner_org": "Сообщество OpenStreetMap",
        "license": "ODbL 1.0",
        "attribution": "© OpenStreetMap contributors",
        "declared_version": "osm-local-2026",
        "published_at": None,
        "last_downloaded_at": "2026-11-28",
        "remote_check_type": "static_local",
    },
    {
        "id": "krasnodar_hydrography",
        "name": "Гидрографическая сеть Краснодарского края",
        "kind": "shapefile",
        "region": "Краснодарский край",
        "local_path": "Py_Geo/shape/krasnodar/water-line.shp",
        "expected_territories": None,
        "require_oktmo": False,
        "source": "OpenStreetMap",
        "source_url": "https://www.openstreetmap.org/",
        "owner_org": "Сообщество OpenStreetMap",
        "license": "ODbL 1.0",
        "attribution": "© OpenStreetMap contributors",
        "declared_version": "osm-local-2026",
        "published_at": None,
        "last_downloaded_at": "2026-11-28",
        "remote_check_type": "static_local",
    },
    {
        "id": "russia_unified_boundaries",
        "name": "Границы субъектов Российской Федерации (GADM / OSM)",
        "kind": "shapefile_dir",
        "region": "Российская Федерация",
        "local_path": "Py_Geo/shape/russia_unified",
        "expected_territories": None,
        "source": "GADM / OpenStreetMap",
        "source_url": "https://gadm.org/",
        "owner_org": "GADM / OpenStreetMap",
        "license": "Academic / ODbL 1.0",
        "attribution": "GADM & OpenStreetMap contributors",
        "declared_version": "local-2026",
        "published_at": None,
        "last_downloaded_at": "2026-11-28",
        "remote_check_type": "static_local",
    },
    {
        "id": "compiled_maps_metadata",
        "name": "Предкомпилированные метаданные региональных карт",
        "kind": "meta_dir",
        "region": "Все регионы GeoAtlas",
        "local_path": "public/maps",
        "expected_territories": None,
        "source": "GeoAtlas Compiler (main.py)",
        "source_url": "https://geoatlas.sfedu.ru/",
        "owner_org": "GeoAtlas / ИНоЗ ЮФУ",
        "license": "CC BY 4.0 / ODbL 1.0",
        "attribution": "GeoAtlas / ИНоЗ ЮФУ",
        "declared_version": "1.5",
        "published_at": None,
        "last_downloaded_at": "2026-11-28",
        "remote_check_type": "static_local",
    },
    {
        "id": "esa_worldcover_10m",
        "name": "Земной покров (ESA WorldCover 10m, муниципальная агрегация)",
        "kind": "land_cover_json",
        "region": "Ростовская область и Краснодарский край",
        "local_path": "public/maps/land_cover_summary.json",
        "expected_territories": 99,
        "expected_regions": {"rostov": 55, "krasnodar": 44},
        "expected_years": ["2020", "2021"],
        "source": "European Space Agency (ESA)",
        "source_url": "https://esa-worldcover.org/en/data-access",
        "owner_org": "European Space Agency (ESA)",
        "license": "CC BY 4.0",
        "attribution": "© ESA WorldCover project 2020 / 2021 (CC BY 4.0)",
        "declared_version": "v100/v200",
        "published_at": "2022-10-28",
        "last_downloaded_at": "2026-11-29",
        "remote_check_type": "static_local",
    },
]

_REQUIRED_REGISTRY_FIELDS = (
    "id", "name", "region", "local_path", "source", "source_url", "owner_org", "license", "attribution"
)


def compute_sha256(file_path: Path) -> Optional[str]:
    if not file_path.exists() or not file_path.is_file():
        return None
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_oktmo8(raw: Any) -> str:
    digits = "".join(ch for ch in str(raw or "").strip() if ch.isdigit())
    return digits[:8]


def _norm_territory_name(name: str) -> str:
    s = (name or "").lower().replace("ё", "е")
    for tok in ("муниципальный район", "муниципальный округ", "городской округ", "город-курорт", "г.о.", "м.р.", "район", "округ", "город", "г."):
        s = s.replace(tok, "")
    return re.sub(r"[^a-zа-я0-9]", "", s)


def _validate_runtime_passport_geometry(
    entry: Dict[str, Any],
    base_dir: Path,
    territories: Dict[str, Any],
    seen_oktmos: set[str],
) -> Tuple[List[str], List[str], List[str]]:
    """Validate prepared runtime municipal geometry actually served to users."""
    runtime_rel = entry["runtime_geometry_ref"]
    runtime_path = base_dir / runtime_rel
    errors: List[str] = []
    warnings: List[str] = []
    info_notes: List[str] = []

    if not runtime_path.exists():
        errors.append(f"Отсутствует подготовленная runtime-геометрия: {runtime_rel}")
        return errors, warnings, info_notes

    try:
        meta_payload = json.loads(runtime_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"Ошибка чтения runtime-геометрии {runtime_rel}: {exc}")
        return errors, warnings, info_notes

    puzzle_items = meta_payload.get("EMBEDDED_PUZZLE_DATA")
    if not isinstance(puzzle_items, list) or not puzzle_items:
        errors.append(f"В runtime-геометрии {runtime_rel} отсутствует или пуст список EMBEDDED_PUZZLE_DATA")
        return errors, warnings, info_notes

    expected_n = entry.get("expected_territories")
    districts = meta_payload.get("EMBEDDED_DISTRICTS")
    if isinstance(districts, list) and expected_n is not None and len(districts) != expected_n:
        errors.append(
            f"Несовпадение числа муниципалитетов в {runtime_rel} (EMBEDDED_DISTRICTS={len(districts)}, ожидалось {expected_n})"
        )

    try:
        from shapely.geometry import shape  # type: ignore
    except Exception as exc:
        warnings.append(f"Проверка валидности полигонов {runtime_rel} пропущена (Shapely недоступен): {exc}")
        shape = None  # type: ignore

    raw_name_to_oktmo = {(t.get("name") or "").strip().lower(): ok for ok, t in territories.items()}
    norm_name_to_oktmo = {_norm_territory_name(t.get("name", "")): ok for ok, t in territories.items()}
    legacy_map = entry.get("legacy_oktmo_map") or {}
    reform_aliases = entry.get("reform_oktmo_aliases") or {}

    seen_ids: set[str] = set()
    matched_oktmos: set[str] = set()
    invalid_geoms = 0

    for idx, item in enumerate(puzzle_items):
        if not isinstance(item, dict):
            errors.append(f"Некорректный элемент геометрии #{idx} в {runtime_rel}")
            continue
        feat_id = str(item.get("id") or "").strip()
        if not feat_id:
            errors.append(f"Пустой идентификатор объекта #{idx} в {runtime_rel}")
        elif feat_id in seen_ids:
            errors.append(f"Дублирующий идентификатор объекта '{feat_id}' в {runtime_rel}")
        else:
            seen_ids.add(feat_id)

        nm = str(item.get("name") or "").strip()
        if not nm:
            errors.append(f"Отсутствует название объекта '{feat_id or idx}' в {runtime_rel}")

        gj = item.get("geojson")
        if not isinstance(gj, dict):
            errors.append(f"Отсутствует GeoJSON объекта '{nm or feat_id or idx}' в {runtime_rel}")
            continue
        geom_obj = gj.get("geometry") if gj.get("type") == "Feature" else gj
        if shape is not None:
            try:
                geom = shape(geom_obj)
                if geom.is_empty or geom.geom_type not in ("Polygon", "MultiPolygon") or not geom.is_valid:
                    invalid_geoms += 1
            except Exception:
                invalid_geoms += 1

        raw_ok = _normalize_oktmo8(item.get("oktmo"))
        raw_ok = legacy_map.get(raw_ok, raw_ok) if raw_ok else ""
        matched_ok = ""
        if raw_ok and raw_ok in territories:
            matched_ok = raw_ok
        elif nm in reform_aliases and reform_aliases[nm] in territories:
            matched_ok = reform_aliases[nm]
        elif nm.lower() in raw_name_to_oktmo:
            matched_ok = raw_name_to_oktmo[nm.lower()]
        else:
            norm_key = _norm_territory_name(nm)
            if norm_key and norm_key in norm_name_to_oktmo:
                matched_ok = norm_name_to_oktmo[norm_key]

        if not matched_ok or matched_ok not in territories:
            errors.append(
                f"Объект '{nm or feat_id}' из {runtime_rel} не сопоставлен с муниципальными паспортами"
            )
        elif matched_ok in matched_oktmos:
            errors.append(
                f"Повторное сопоставление runtime-геометрии для ОКТМО {matched_ok} ({nm}) в {runtime_rel}"
            )
        else:
            matched_oktmos.add(matched_ok)

    if invalid_geoms > 0:
        errors.append(f"Обнаружено {invalid_geoms} невалидных или пустых полигонов в {runtime_rel}")

    missing_in_runtime = seen_oktmos - matched_oktmos
    if missing_in_runtime:
        errors.append(
            f"Для {len(missing_in_runtime)} ОКТМО паспортов отсутствует геометрия в {runtime_rel}"
        )

    if expected_n is not None and len(matched_oktmos) != expected_n:
        errors.append(
            f"Фактическое покрытие геометрии в {runtime_rel}: {len(matched_oktmos)} из {expected_n} МО"
        )

    if not errors:
        target_cnt = expected_n if expected_n is not None else len(territories)
        info_notes.append(
            f"Проверена подготовленная runtime-геометрия {runtime_rel}: {len(matched_oktmos)}/{target_cnt} МО, валидность полигонов, уникальность ID и ОКТМО подтверждены."
        )

    return errors, warnings, info_notes


def _check_remote_tochno_bdmo(declared_version: str) -> Dict[str, Any]:
    """Lightweight metadata check on https://tochno.st/datasets/bdmo (never downloads archives)."""
    url = "https://tochno.st/datasets/bdmo"
    req = urllib.request.Request(url, headers={"User-Agent": "GeoAtlas-QualityMonitor/1.5"})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            html = resp.read(160000).decode("utf-8", errors="replace")
        versions = sorted(set(re.findall(r"v(20\d{6})", html)))
        remote_ver = f"v{versions[-1]}" if versions else None
        if not remote_ver:
            return {
                "freshness_status": "unknown",
                "remote_version": None,
                "newer_available": False,
                "etag": headers.get("etag"),
                "last_modified": headers.get("last-modified"),
                "note": "Версия каталога на странице источника не распознана.",
            }
        if remote_ver > declared_version:
            return {
                "freshness_status": "stale",
                "remote_version": remote_ver,
                "newer_available": True,
                "etag": headers.get("etag"),
                "last_modified": headers.get("last-modified"),
                "note": f"Найдена более новая версия источника: {remote_ver} (текущая {declared_version}).",
            }
        return {
            "freshness_status": "fresh",
            "remote_version": remote_ver,
            "newer_available": False,
            "etag": headers.get("etag"),
            "last_modified": headers.get("last-modified"),
            "note": f"Подтверждена актуальная версия источника: {remote_ver}.",
        }
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return {
            "freshness_status": "unknown",
            "remote_version": None,
            "newer_available": False,
            "note": f"Внешний источник временно недоступен ({exc}).",
        }


def _validate_passport_json(
    entry: Dict[str, Any],
    base_dir: Path,
) -> Dict[str, Any]:
    file_path = base_dir / entry["local_path"]
    errors: List[str] = []
    warnings: List[str] = []
    indicator_reports: List[Dict[str, Any]] = []

    if not file_path.exists():
        return {
            "check_result": "fail",
            "errors": [f"Отсутствует файл набора данных: {entry['local_path']}"],
            "warnings": [],
            "indicators": [],
            "latest_stat_year": None,
            "coverage_pct": 0.0,
            "missing_total": 0,
            "generated_at": None,
            "actual_version": None,
            "territory_count": 0,
        }

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "check_result": "fail",
            "errors": [f"Ошибка чтения JSON: {exc}"],
            "warnings": [],
            "indicators": [],
            "latest_stat_year": None,
            "coverage_pct": 0.0,
            "missing_total": 0,
            "generated_at": None,
            "actual_version": None,
            "territory_count": 0,
        }

    meta = payload.get("metadata") or {}
    territories = payload.get("territories") or {}
    actual_version = meta.get("dataset_version")
    generated_at = meta.get("updated_at")

    if entry.get("declared_version") and actual_version and actual_version != entry["declared_version"]:
        warnings.append(
            f"Несовпадение версии: в реестре {entry['declared_version']}, в файле {actual_version}."
        )

    for req_meta in ("license", "attribution", "dataset_version", "updated_at"):
        if not meta.get(req_meta):
            errors.append(f"Отсутствует обязательное метаполе metadata.{req_meta}")

    expected_n = entry.get("expected_territories")
    if expected_n is not None and len(territories) != expected_n:
        errors.append(f"Ожидалось {expected_n} территорий, найдено {len(territories)}")

    # Validate 8-digit OKTMO uniqueness & geometry alignment
    seen_oktmos = set()
    for ok_key, t_obj in territories.items():
        ok8 = _normalize_oktmo8(t_obj.get("oktmo") or ok_key)
        if len(ok8) != 8 or ok8 in seen_oktmos:
            errors.append(f"Некорректный или дублирующий ОКТМО: {ok_key!r}")
        seen_oktmos.add(ok8)

    geom_rel = entry.get("geometry_ref")
    runtime_rel = entry.get("runtime_geometry_ref")
    info_notes: List[str] = []
    diagnostic_scope = "source"

    if runtime_rel:
        rt_errors, rt_warnings, rt_info = _validate_runtime_passport_geometry(
            entry, base_dir, territories, seen_oktmos
        )
        errors.extend(rt_errors)
        warnings.extend(rt_warnings)
        info_notes.extend(rt_info)

    if geom_rel:
        geom_path = base_dir / geom_rel
        if not geom_path.exists():
            if runtime_rel:
                diagnostic_scope = "runtime_compiled"
                info_notes.insert(
                    0,
                    f"Исходный файл {geom_rel} используется при подготовке ресурсов (build-time) и не требуется во время работы приложения.",
                )
            else:
                warnings.append(f"Связанный файл геометрии не найден: {geom_rel}")
        else:
            if runtime_rel:
                diagnostic_scope = "source_and_runtime"
            gpd, gpd_err = _import_geopandas()
            if gpd is None:
                warnings.append(f"Проверка геометрии {geom_rel} пропущена (GeoPandas недоступен): {gpd_err}")
            else:
                try:
                    gdf = gpd.read_file(geom_path)
                    legacy_map = entry.get("legacy_oktmo_map") or {}
                    shp_oktmos = {
                        legacy_map.get(_normalize_oktmo8(ok), _normalize_oktmo8(ok))
                        for ok in gdf["oktmo"]
                    }
                    if shp_oktmos != seen_oktmos:
                        errors.append(
                            f"Расхождение ОКТМО с геометрией ({len(shp_oktmos)} в SHP vs {len(seen_oktmos)} в JSON)"
                        )
                except Exception as exc:
                    warnings.append(f"Не удалось проверить геометрию {geom_rel}: {exc}")

    # Per-indicator checks
    ind_meta_map = meta.get("indicators") or {}
    total_missing = 0
    all_latest_years: List[int] = []
    coverage_values: List[float] = []
    non_negative_keys = {
        "population_avg", "births", "deaths", "investments_per_capita",
        "agriculture_output", "housing_commissioned", "population_density",
    }

    for ind_key, ind_meta in ind_meta_map.items():
        years_list: List[int] = []
        with_data = 0
        missing_latest = 0
        latest_yr = ind_meta.get("latest_year")
        if isinstance(latest_yr, int):
            all_latest_years.append(latest_yr)

        for ok_key, t_obj in territories.items():
            t_ind = (t_obj.get("indicators") or {}).get(ind_key) or {}
            series = t_ind.get("series") or {}
            for yr_str, val in series.items():
                if str(yr_str).isdigit():
                    years_list.append(int(yr_str))
                if val is not None and ind_key in non_negative_keys and float(val) < 0:
                    errors.append(f"Отрицательное значение {val} в {ok_key}/{ind_key}/{yr_str}")
            if latest_yr is not None:
                lv = series.get(str(latest_yr))
                if lv is None:
                    missing_latest += 1
                else:
                    with_data += 1

        # Derived consistency checks
        if ind_key == "natural_growth":
            for ok_key, t_obj in territories.items():
                inds = t_obj.get("indicators") or {}
                bs = (inds.get("births") or {}).get("series") or {}
                ds = (inds.get("deaths") or {}).get("series") or {}
                gs = (inds.get("natural_growth") or {}).get("series") or {}
                for yr_str in set(bs) & set(ds):
                    if bs[yr_str] is not None and ds[yr_str] is not None:
                        if gs.get(yr_str) != bs[yr_str] - ds[yr_str]:
                            errors.append(f"Несогласованный расчёт natural_growth для {ok_key}/{yr_str}")
                            break

        expected_cnt = len(territories) if expected_n is None else expected_n
        cov_pct = round((with_data / expected_cnt) * 100.0, 1) if expected_cnt > 0 else 0.0
        coverage_values.append(cov_pct)
        total_missing += missing_latest
        if missing_latest > 0:
            warnings.append(f"Показатель {ind_key}: пропуски за {latest_yr} г. у {missing_latest} МО")

        indicator_reports.append({
            "key": ind_key,
            "code": ind_meta.get("code", "—"),
            "name": ind_meta.get("name", ind_key),
            "unit": ind_meta.get("unit", "—"),
            "first_year": min(years_list) if years_list else None,
            "latest_year": latest_yr,
            "territories_with_data": with_data,
            "expected_territories": expected_cnt,
            "missing_count": missing_latest,
            "coverage_pct": cov_pct,
            "source": entry["source"],
            "derived_formula": ind_meta.get("derived_formula"),
        })

    avg_cov = round(sum(coverage_values) / len(coverage_values), 1) if coverage_values else 0.0
    check_res = "fail" if errors else ("warn" if warnings else "pass")
    return {
        "check_result": check_res,
        "diagnostic_scope": diagnostic_scope,
        "errors": errors,
        "warnings": warnings,
        "info_notes": info_notes,
        "indicators": indicator_reports,
        "latest_stat_year": max(all_latest_years) if all_latest_years else None,
        "coverage_pct": avg_cov,
        "missing_total": total_missing,
        "generated_at": generated_at,
        "actual_version": actual_version,
        "territory_count": len(territories),
    }


def _validate_land_cover_json(
    entry: Dict[str, Any],
    base_dir: Path,
) -> Dict[str, Any]:
    file_path = base_dir / entry["local_path"]
    errors: List[str] = []
    warnings: List[str] = []

    if not file_path.exists():
        return {
            "check_result": "fail",
            "errors": [f"Отсутствует файл набора данных земного покрова: {entry['local_path']}"],
            "warnings": [],
            "indicators": [],
            "latest_stat_year": None,
            "coverage_pct": 0.0,
            "missing_total": 0,
            "generated_at": None,
            "actual_version": None,
            "territory_count": 0,
        }

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {
            "check_result": "fail",
            "errors": [f"Ошибка чтения JSON земного покрова: {exc}"],
            "warnings": [],
            "indicators": [],
            "latest_stat_year": None,
            "coverage_pct": 0.0,
            "missing_total": 0,
            "generated_at": None,
            "actual_version": None,
            "territory_count": 0,
        }

    meta = payload.get("metadata") or {}
    regions = payload.get("regions") or {}
    products = meta.get("products") or {}
    classes_meta = meta.get("classes") or {}

    for req_meta in ("license", "attribution", "source_url", "methodology_warning"):
        if not meta.get(req_meta):
            errors.append(f"Отсутствует обязательное метаполе metadata.{req_meta}")
    if not classes_meta:
        errors.append("Отсутствует справочник классов metadata.classes")
    if "2020" not in products or "2021" not in products:
        errors.append("В metadata.products должны быть указаны версии продуктов за 2020 и 2021 гг.")

    actual_version = "v100/v200" if ("v100" in str(products.get("2020", "")) and "v200" in str(products.get("2021", ""))) else str(products)
    if entry.get("declared_version") and actual_version != entry["declared_version"]:
        warnings.append(f"Версия продуктов отличается от заявленной: {actual_version} != {entry['declared_version']}")

    expected_regions = entry.get("expected_regions") or {"rostov": 55, "krasnodar": 44}
    expected_years = entry.get("expected_years") or ["2020", "2021"]
    total_territories = 0
    coverage_samples: List[float] = []

    for rk, exp_cnt in expected_regions.items():
        reg_obj = regions.get(rk)
        if not reg_obj:
            errors.append(f"Отсутствует регион '{rk}' в наборе земного покрова")
            continue
        terrs = reg_obj.get("territories") or {}
        total_territories += len(terrs)
        if len(terrs) != exp_cnt:
            errors.append(f"Регион {rk}: ожидалось {exp_cnt} территорий, найдено {len(terrs)}")

        for ok, t_obj in terrs.items():
            area_km2 = t_obj.get("area_km2")
            if area_km2 is None or float(area_km2) <= 0:
                errors.append(f"Некорректная площадь территории {rk}:{ok} ({area_km2})")
                continue
            yrs_obj = t_obj.get("years") or {}
            for yr in expected_years:
                ydata = yrs_obj.get(yr)
                if not ydata:
                    errors.append(f"Отсутствует год {yr} для {rk}:{ok}")
                    continue
                cov = ydata.get("valid_coverage_pct")
                valid_area = ydata.get("valid_area_km2")
                nodata_km2 = ydata.get("nodata_km2")
                if cov is None or not 0 <= float(cov) <= 100 or valid_area is None or float(valid_area) < 0:
                    errors.append(f"Некорректное валидное покрытие для {rk}:{ok}/{yr}")
                else:
                    coverage_samples.append(float(cov))
                    if float(cov) == 0:
                        warnings.append(f"Полностью отсутствует валидное покрытие для {rk}:{ok}/{yr}")
                    elif float(cov) < 95.0:
                        warnings.append(f"Низкое покрытие ({cov}%) для {rk}:{ok}/{yr}")
                if nodata_km2 is None or float(nodata_km2) < 0:
                    errors.append(f"Некорректный nodata_km2 для {rk}:{ok}/{yr}")

                cls_map = ydata.get("classes") or {}
                if not cls_map:
                    errors.append(f"Отсутствуют классы земного покрова для {rk}:{ok}/{yr}")
                    continue
                share_sum = 0.0
                for cid, cobj in cls_map.items():
                    if cid not in classes_meta:
                        errors.append(f"Неизвестный класс '{cid}' в {rk}:{ok}/{yr}")
                    c_area = float(cobj.get("area_km2", -1))
                    share_value = cobj.get("share_pct")
                    c_share = float(share_value) if share_value is not None else None
                    if c_area < 0 or (c_share is not None and c_share < 0):
                        errors.append(f"Отрицательная площадь или доля класса {cid} в {rk}:{ok}/{yr}")
                    if valid_area is not None and float(valid_area) == 0:
                        if c_area != 0 or c_share is not None:
                            errors.append(f"При NoData площадь и доля класса {cid} должны быть 0 и null в {rk}:{ok}/{yr}")
                    elif c_share is None:
                        errors.append(f"При валидном покрытии отсутствует доля класса {cid} в {rk}:{ok}/{yr}")
                    else:
                        share_sum += c_share
                if valid_area is not None and float(valid_area) > 0 and not (98.5 <= share_sum <= 101.5):
                    errors.append(f"Сумма долей классов {share_sum:.2f}% вне допуска [98.5, 101.5] в {rk}:{ok}/{yr}")

    avg_cov = round(sum(coverage_samples) / len(coverage_samples), 2) if coverage_samples else 0.0
    check_res = "fail" if errors else ("warn" if warnings else "pass")
    return {
        "check_result": check_res,
        "errors": errors,
        "warnings": warnings,
        "indicators": [
            {
                "key": "esa_worldcover_classes",
                "code": "WC-10m",
                "name": "Доли классов земного покрова (11 классов)",
                "unit": "% / км²",
                "first_year": 2020,
                "latest_year": 2021,
                "territories_with_data": total_territories,
                "expected_territories": sum(expected_regions.values()),
                "missing_count": max(0, sum(expected_regions.values()) - total_territories),
                "coverage_pct": avg_cov,
                "source": entry["source"],
                "derived_formula": "Площадь пикселей по широте / эталонная площадь Альберса",
            }
        ],
        "latest_stat_year": 2021 if not errors else None,
        "coverage_pct": avg_cov,
        "missing_total": max(0, sum(expected_regions.values()) - total_territories),
        "generated_at": entry.get("last_downloaded_at"),
        "actual_version": actual_version,
        "territory_count": total_territories,
    }


def _validate_spatial_entry(entry: Dict[str, Any], base_dir: Path) -> Dict[str, Any]:
    target = base_dir / entry["local_path"]
    errors: List[str] = []
    warnings: List[str] = []
    territory_count = 0

    if not target.exists():
        return {
            "check_result": "fail",
            "errors": [f"Путь не найден: {entry['local_path']}"],
            "warnings": [],
            "indicators": [],
            "latest_stat_year": None,
            "coverage_pct": 0.0,
            "missing_total": 0,
            "generated_at": None,
            "actual_version": entry.get("declared_version"),
            "territory_count": 0,
        }

    if entry["kind"] == "shapefile":
        gpd, gpd_err = _import_geopandas()
        if gpd is None:
            warnings.append(f"Проверка Shapefile пропущена (GeoPandas недоступен): {gpd_err}")
        else:
            try:
                gdf = gpd.read_file(target)
                territory_count = len(gdf)
                exp = entry.get("expected_territories")
                if exp is not None and territory_count != exp:
                    errors.append(f"Ожидалось {exp} объектов, найдено {territory_count}")
                if entry.get("require_oktmo"):
                    if "oktmo" not in gdf.columns:
                        errors.append("Отсутствует обязательный атрибут oktmo")
                    else:
                        null_ok = int(gdf["oktmo"].isna().sum())
                        if null_ok > 0:
                            errors.append(f"Пропущен код ОКТМО у {null_ok} объектов")
            except Exception as exc:
                errors.append(f"Ошибка чтения Shapefile: {exc}")
    elif entry["kind"] == "shapefile_dir":
        shps = list(target.glob("*.shp"))
        territory_count = len(shps)
        if not shps:
            errors.append("В каталоге не найдены файлы .shp")
    elif entry["kind"] == "meta_dir":
        metas = list(target.glob("*_meta.json"))
        territory_count = len(metas)
        if not metas:
            errors.append("Не найдены файлы *_meta.json")

    cov_pct = 100.0 if not errors else 0.0
    return {
        "check_result": "fail" if errors else ("warn" if warnings else "pass"),
        "errors": errors,
        "warnings": warnings,
        "indicators": [],
        "latest_stat_year": None,
        "coverage_pct": cov_pct,
        "missing_total": 0,
        "generated_at": entry.get("last_downloaded_at"),
        "actual_version": entry.get("declared_version"),
        "territory_count": territory_count,
    }


def _validate_compiled_region(entry: Dict[str, Any], base_dir: Path) -> Dict[str, Any]:
    """Validate the resources actually served by the image when source SHP is absent."""
    region = "rostov" if entry["id"].startswith("rostov_") else "krasnodar"
    maps = base_dir / "public" / "maps"
    errors: List[str] = []
    count = 0
    meta_path = maps / f"{region}_meta.json"
    html_path = maps / f"{region}_quiz_map.html"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        html = html_path.read_text(encoding="utf-8")
        districts = meta["EMBEDDED_DISTRICTS"]
        expected_count = entry.get("expected_territories")
        if not isinstance(districts, list) or (expected_count is not None and len(districts) != expected_count):
            errors.append("Неверное количество муниципалитетов в подготовленной карте")
        if any(not item.get("name") for item in districts):
            errors.append("В подготовленной карте отсутствуют названия муниципалитетов")
        count = len(districts)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append(f"Метаданные или HTML подготовленной карты недоступны: {exc}")
        html = ""
    if entry["id"].endswith("hydrography"):
        for layer in ("rivers", "water_bodies"):
            candidates = list(maps.glob(f"{region}_{layer}_*.geojson.gz"))
            if len(candidates) != 1:
                errors.append(f"Ожидался один подготовленный ресурс {layer}, найдено {len(candidates)}")
                continue
            path = candidates[0]
            if path.name.removesuffix(".gz") not in html:
                errors.append(f"Подготовленный ресурс {path.name} не подключён к карте")
            try:
                with gzip.open(path, "rt", encoding="utf-8") as stream:
                    features = json.load(stream)["features"]
                if not isinstance(features, list) or not features:
                    errors.append(f"Подготовленный ресурс {path.name} пуст")
                else:
                    count += len(features)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(f"Подготовленный ресурс {path.name} повреждён: {exc}")
    info_notes = []
    if not (base_dir / entry["local_path"]).exists():
        info_notes.append(
            f"Исходный файл {entry['local_path']} используется при подготовке ресурсов (build-time) и не требуется во время работы приложения; проверены подготовленные runtime-ресурсы."
        )
    return {
        "check_result": "fail" if errors else "pass", "errors": errors, "warnings": [],
        "info_notes": info_notes,
        "indicators": [], "latest_stat_year": None,
        "coverage_pct": 0.0 if errors else 100.0, "missing_total": 0,
        "generated_at": entry.get("last_downloaded_at"),
        "actual_version": entry.get("declared_version"), "territory_count": count,
    }


def evaluate_dataset(
    entry: Dict[str, Any],
    base_dir: Path = BASE_DIR,
    check_remote: bool = False,
    remote_checker: Any = None,
) -> Dict[str, Any]:
    missing_meta = [f for f in _REQUIRED_REGISTRY_FIELDS if not entry.get(f)]
    file_path = base_dir / entry["local_path"]
    is_file = file_path.exists() and file_path.is_file()
    size_bytes = file_path.stat().st_size if is_file else (
        sum(f.stat().st_size for f in file_path.rglob("*") if f.is_file()) if file_path.exists() else 0
    )
    sha256 = compute_sha256(file_path) if is_file else None

    diagnostic_scope = "source"
    if entry["id"] == "russia_unified_boundaries" and not file_path.exists():
        val_res = {"check_result": "not_applicable", "errors": [], "warnings": [],
                   "indicators": [], "latest_stat_year": None, "coverage_pct": None,
                   "missing_total": 0, "generated_at": None, "actual_version": None,
                   "territory_count": 0}
        diagnostic_scope = "disabled_source"
    elif entry["kind"] == "shapefile" and not file_path.exists() and entry["id"].split("_")[0] in {"rostov", "krasnodar"}:
        val_res = _validate_compiled_region(entry, base_dir)
        diagnostic_scope = "runtime_compiled"
    elif entry["kind"] == "passport_json":
        val_res = _validate_passport_json(entry, base_dir)
        diagnostic_scope = val_res.get("diagnostic_scope", "source")
    elif entry["kind"] == "land_cover_json":
        val_res = _validate_land_cover_json(entry, base_dir)
    else:
        val_res = _validate_spatial_entry(entry, base_dir)

    if entry["kind"] == "shapefile" and diagnostic_scope == "source" and entry["id"].split("_")[0] in {"rostov", "krasnodar"}:
        runtime_result = _validate_compiled_region(entry, base_dir)
        diagnostic_scope = "source_and_runtime"
        if runtime_result["errors"]:
            val_res["errors"].extend(runtime_result["errors"])
            val_res["check_result"] = "fail"

    if missing_meta:
        val_res["errors"].append(f"Не заполнены обязательные поля реестра: {', '.join(missing_meta)}")
        val_res["check_result"] = "fail"

    # Freshness status (decoupled from check_result & never false 'stale' on network failure)
    remote_info: Dict[str, Any] = {
        "freshness_status": "not_checked",
        "remote_version": None,
        "newer_available": False,
        "note": "Локальная проверка выполнена без обращения к внешним серверам.",
    }
    if check_remote and entry.get("remote_check_type") == "tochno_bdmo":
        checker = remote_checker or _check_remote_tochno_bdmo
        remote_info = checker(entry.get("declared_version", ""))
        if val_res["check_result"] != "pass" and remote_info["freshness_status"] == "fresh":
            remote_info["freshness_status"] = "attention"
    source_availability = "available" if check_remote and remote_info["freshness_status"] in ("fresh", "stale") else (
        "unavailable" if check_remote and remote_info["freshness_status"] == "unknown" else "not_checked"
    )
    license_status = "requires_review" if entry["id"] in ("russia_unified_boundaries", "compiled_maps_metadata") else "documented"

    return {
        "id": entry["id"],
        "name": entry["name"],
        "kind": entry["kind"],
        "diagnostic_scope": diagnostic_scope,
        "region": entry["region"],
        "local_path": entry["local_path"],
        "source": entry["source"],
        "source_url": entry["source_url"],
        "owner_org": entry["owner_org"],
        "license": entry["license"],
        "attribution": entry["attribution"],
        "declared_version": entry.get("declared_version"),
        "actual_version": val_res["actual_version"],
        "published_at": entry.get("published_at"),
        "last_downloaded_at": entry.get("last_downloaded_at"),
        "generated_at": val_res["generated_at"],
        "last_checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sha256": sha256,
        "size_bytes": size_bytes,
        "territory_count": val_res["territory_count"],
        "expected_territories": entry.get("expected_territories"),
        "latest_stat_year": val_res["latest_stat_year"],
        "coverage_pct": val_res["coverage_pct"],
        "missing_total": val_res["missing_total"],
        "check_result": val_res["check_result"],
        "freshness_status": remote_info["freshness_status"],
        "source_availability_status": source_availability,
        "license_status": license_status,
        "local_version": val_res["actual_version"],
        "newer_available": bool(remote_info.get("newer_available", False)),
        "remote_version": remote_info.get("remote_version"),
        "freshness_note": remote_info.get("note", ""),
        "errors": val_res["errors"],
        "warnings": val_res["warnings"],
        "info_notes": val_res.get("info_notes", []),
        "indicators": val_res["indicators"],
    }


def build_quality_report(
    registry: Optional[List[Dict[str, Any]]] = None,
    base_dir: Path = BASE_DIR,
    check_remote: bool = False,
    remote_checker: Any = None,
) -> Dict[str, Any]:
    items = registry if registry is not None else DATA_REGISTRY
    results = [
        evaluate_dataset(entry, base_dir=base_dir, check_remote=check_remote, remote_checker=remote_checker)
        for entry in items
    ]
    passed = sum(1 for r in results if r["check_result"] == "pass")
    warned = sum(1 for r in results if r["check_result"] == "warn")
    failed = sum(1 for r in results if r["check_result"] == "fail")
    not_applicable = sum(1 for r in results if r["check_result"] == "not_applicable")
    stale_count = sum(1 for r in results if r["freshness_status"] == "stale")
    unknown_count = sum(1 for r in results if r["freshness_status"] == "unknown")
    not_checked_count = sum(1 for r in results if r["freshness_status"] == "not_checked")

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "check_remote": bool(check_remote),
        "summary": {
            "total_datasets": len(results),
            "passed": passed,
            "warned": warned,
            "failed": failed,
            "not_applicable": not_applicable,
            "stale": stale_count,
            "unknown": unknown_count,
            "not_checked": not_checked_count,
            "overall_status": "fail" if failed > 0 else ("warn" if warned > 0 or stale_count > 0 else "pass"),
        },
        "datasets": results,
    }


def get_public_sources_summary(base_dir: Path = BASE_DIR) -> Dict[str, Any]:
    """Safe public summary of data sources & update dates without internal paths or infra details."""
    sources: List[Dict[str, Any]] = []
    for entry in DATA_REGISTRY:
        if entry["kind"] not in ("passport_json", "shapefile", "land_cover_json"):
            continue
        updated_at = entry.get("published_at") or entry.get("last_downloaded_at")
        if entry["kind"] == "passport_json":
            p = base_dir / entry["local_path"]
            if p.exists():
                try:
                    meta = json.loads(p.read_text(encoding="utf-8")).get("metadata") or {}
                    updated_at = meta.get("updated_at") or updated_at
                except Exception:
                    pass
        sources.append({
            "name": entry["name"],
            "region": entry["region"],
            "source": entry["source"],
            "license": entry["license"],
            "updated_at": updated_at,
        })
    return {"sources": sources}
