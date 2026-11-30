"""
GeoAtlas — Centralized Catalog of Geographic & Statistical Datasets (Stage 4).
Documents sources, products, temporal coverage, resolution, licenses, methodology, and limitations.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List
import worldcover as worldcover_module

BASE_DIR = Path(__file__).resolve().parent


def _dataset_status(entry_id: str, fallback_path: Path) -> str:
    try:
        import geodata_monitor
        entry = next((e for e in geodata_monitor.DATA_REGISTRY if e.get("id") == entry_id), None)
        if entry is not None:
            res = geodata_monitor.evaluate_dataset(entry, base_dir=BASE_DIR, check_remote=False)
            if res["check_result"] == "pass":
                return "verified"
            if res["check_result"] == "warn":
                return "verified_with_warnings"
            return "invalid" if fallback_path.is_file() else "missing"
    except Exception:
        pass
    return "verified" if fallback_path.is_file() else "missing"


def get_geodata_catalog() -> List[Dict[str, Any]]:
    lc_status = _dataset_status("esa_worldcover_10m", BASE_DIR / "public" / "maps" / "land_cover_summary.json")
    rostov_status = _dataset_status("rostov_passports", BASE_DIR / "public" / "maps" / "rostov_passports.json")
    krasnodar_status = _dataset_status("krasnodar_passports", BASE_DIR / "public" / "maps" / "krasnodar_passports.json")

    catalog = [
        {
            "id": "rostov_bdmo_passports",
            "title": "Муниципальные паспорта Ростовской области",
            "organization": "Росстат; обработка: «Если быть точным»",
            "product": "БД ПМО «Муниципальная статистика России с 2005 года»",
            "temporal_range": "2006–2025 (зависит от показателя)",
            "spatial_resolution": "55 территорий верхнего уровня (43 МР, 12 ГО)",
            "coverage": "Ростовская область",
            "license": "CC BY 4.0",
            "source_url": "https://tochno.st/datasets/bdmo",
            "methodology": "Сопоставление по 8-значному коду ОКТМО; плотность населения и естественный прирост — производные показатели. Исторические значения отображаются на современных границах.",
            "downloaded_at": "2026-11-28",
            "version": "v20260928",
            "status": rostov_status,
            "limitations": "Пропуски (null) сохраняются без замены на 0; отдельные показатели (рождаемость/смертность) доступны за 2010–2023 гг.",
        },
        {
            "id": "krasnodar_bdmo_passports",
            "title": "Муниципальные паспорта Краснодарского края",
            "organization": "Росстат; обработка: «Если быть точным»",
            "product": "БД ПМО «Муниципальная статистика России с 2005 года»",
            "temporal_range": "2006–2025 (зависит от показателя)",
            "spatial_resolution": "44 территории верхнего уровня",
            "coverage": "Краснодарский край (без учёта ФТ Сириус как отдельной единицы в исходной геометрии)",
            "license": "CC BY 4.0",
            "source_url": "https://tochno.st/datasets/bdmo",
            "methodology": "Сопоставление по ОКТМО с учётом муниципальной реформы 5 округов (переход от старых ОКТМО к актуальным окружным кодам).",
            "downloaded_at": "2026-11-28",
            "version": "v20260928",
            "status": krasnodar_status,
            "limitations": "При межрегиональных и межвременных сравнениях следует учитывать преобразование 5 муниципальных районов в муниципальные округа.",
        },
        {
            "id": "esa_worldcover_10m",
            "title": "Земной покров (ESA WorldCover 10m)",
            "organization": "European Space Agency (ESA)",
            "product": "ESA WorldCover 10m 2020 (v100) и 2021 (v200)",
            "temporal_range": "2020, 2021",
            "spatial_resolution": "10 м (0.0000833°)",
            "coverage": "Ростовская область (55 территорий) и Краснодарский край (44 территории)",
            "license": "CC BY 4.0",
            "source_url": "https://esa-worldcover.org/en/data-access",
            "methodology": "Спутниковая классификация Sentinel-1/Sentinel-2 (11 классов). Площадь пикселей рассчитана с учётом широты и пересечения с полигонами; эталонная площадь — Albers Equal-Area.",
            "downloaded_at": "2026-11-29",
            "version": "v100 (2020) / v200 (2021)",
            "status": lc_status,
            "limitations": "Отражает физический покров, а не юридические категории земель. v100 (2020) и v200 (2021) созданы разными версиями алгоритма — различия между ними требуют осторожной интерпретации.",
        },
        {
            "id": "osm_municipal_boundaries",
            "title": "Муниципальные границы Юга России",
            "organization": "Сообщество OpenStreetMap",
            "product": "Границы муниципальных образований (Shapefile / облегчённый GeoJSON)",
            "temporal_range": "Актуальный срез 2026",
            "spatial_resolution": "Векторные полигоны (EPSG:4326 / EPSG:3857)",
            "coverage": "Ростовская область, Краснодарский край",
            "license": "ODbL 1.0",
            "source_url": "https://www.openstreetmap.org/",
            "methodology": "Топологическая проверка (buffer(0)), сопоставление с ОКТМО.",
            "downloaded_at": "2026-11-26",
            "version": "osm-local-2026",
            "status": "verified",
            "limitations": "Используется как единая пространственная основа для отображения исторических рядов.",
        },
        {
            "id": "russia_boundaries",
            "title": "Административно-территориальное деление России",
            "organization": "GADM / OpenStreetMap",
            "product": "Границы субъектов Российской Федерации",
            "temporal_range": "Актуальный срез",
            "spatial_resolution": "Векторные полигоны",
            "coverage": "Российская Федерация",
            "license": "Условия GADM и ODbL требуют раздельной проверки для производной карты",
            "source_url": "https://gadm.org/",
            "methodology": "Общероссийская карта субъектов (управляется флагом RUSSIA_MAP_ENABLED).",
            "downloaded_at": "2026-11-26",
            "version": "v4.1",
            "status": "present_unverified",
            "limitations": "В интерфейсе скрыта по умолчанию флагом RUSSIA_MAP_ENABLED=False. Право распространения производной карты требует отдельной проверки условий обоих источников.",
        },
    ]
    for item in catalog:
        if item["id"] == "osm_municipal_boundaries":
            item["status"] = "present_unverified"
        item["structure_status"] = item["status"]
        item["source_availability_status"] = "not_checked"
        item["freshness_status"] = "not_checked"
        item["license_status"] = "requires_review" if item["id"] == "russia_boundaries" else "documented"
        item["checked_at"] = None
        item["boundary_version"] = "osm-local-2026" if item["id"] != "russia_boundaries" else "v4.1 / OSM local 2026 (точное соответствие требует сверки)"
    worldcover = next(item for item in catalog if item["id"] == "esa_worldcover_10m")
    worldcover["raster_artifact"] = worldcover_module.TILE_DB.relative_to(BASE_DIR).as_posix()
    worldcover["raster_status"] = "verified" if worldcover_module.archive_health()["ok"] else "invalid"
    worldcover["derived_from"] = [
        "ESA WorldCover 2020 v100 / 2021 v200",
        "public/maps/land_cover_summary.json — муниципальная агрегация",
        f"{worldcover_module.TILE_DB.relative_to(BASE_DIR).as_posix()} — передискретизированные веб-тайлы",
        "public/maps/worldcover_boundaries.json.gz — маска регионов",
    ]
    russia = next(item for item in catalog if item["id"] == "russia_boundaries")
    russia["source_components"] = [
        {"organization": "GADM", "source_url": "https://gadm.org/", "license_status": "requires_review"},
        {"organization": "OpenStreetMap contributors", "source_url": "https://www.openstreetmap.org/", "license": "ODbL 1.0"},
    ]
    return catalog
