"""
GeoAtlas — Centralized Catalog of Geographic & Statistical Datasets (Stage 4).
Documents sources, products, temporal coverage, resolution, licenses, methodology, and limitations.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

BASE_DIR = Path(__file__).resolve().parent


def get_geodata_catalog() -> List[Dict[str, Any]]:
    lc_exists = (BASE_DIR / "public" / "maps" / "land_cover_summary.json").is_file()
    rostov_exists = (BASE_DIR / "public" / "maps" / "rostov_passports.json").is_file()
    krasnodar_exists = (BASE_DIR / "public" / "maps" / "krasnodar_passports.json").is_file()

    return [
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
            "status": "verified" if rostov_exists else "missing",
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
            "status": "verified" if krasnodar_exists else "missing",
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
            "status": "verified" if lc_exists else "pending_etl",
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
            "license": "GADM / ODbL 1.0",
            "source_url": "https://gadm.org/",
            "methodology": "Общероссийская карта субъектов (управляется флагом RUSSIA_MAP_ENABLED).",
            "downloaded_at": "2026-11-26",
            "version": "v4.1",
            "status": "verified",
            "limitations": "В интерфейсе скрыта по умолчанию флагом RUSSIA_MAP_ENABLED=False до завершения академической доработки.",
        },
    ]
