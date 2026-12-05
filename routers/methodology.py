"""Public /methodology page and /api/methodology registry endpoint."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

import geodata_catalog

BASE_DIR = Path(__file__).resolve().parent.parent
router = APIRouter(tags=["methodology"])


@router.get("/methodology", response_class=HTMLResponse, response_model=None)
def methodology_page():
    html_path = BASE_DIR / "methodology.html"
    if html_path.is_file():
        return HTMLResponse(content=html_path.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache, must-revalidate"})
    return HTMLResponse("<h1>Источники и методология GeoAtlas</h1>", status_code=200)


@router.get("/api/methodology")
def api_methodology() -> dict[str, Any]:
    datasets = list(geodata_catalog.get_geodata_catalog())
    datasets.extend([
        {
            "id": "copernicus_dem_glo30",
            "name": "Цифровая модель поверхности Copernicus DEM GLO-30",
            "source": "European Space Agency / DLR / Airbus (AWS Open Data)",
            "source_url": "https://registry.opendata.aws/copernicus-dem/",
            "version": "2021 release (EGM2008)",
            "coverage": "Ростовская область и Краснодарский край (+10 км буфер)",
            "license": "Copernicus DEM License (свободное воспроизведение с обязательной атрибуцией)",
            "resolution": "1 угловая секунда (~30 м исходная); веб-тайлы z6–z11 (~50 м/пкс)",
            "method": "Передискретизация EPSG:4326 -> EPSG:3857 (bilinear), кодирование Terrarium RGB (шаг 1/256 м), сохранение NoData.",
            "limitations": "Является DSM (включает здания и растительность), а не DTM; не заменяет официальные геодезические пункты.",
            "updated_at": "2026-12-03",
        },
        {
            "id": "terrain_morphometry",
            "name": "Морфометрические показатели рельефа",
            "source": "Производные от Copernicus DEM GLO-30 и ESA WorldCover 2021",
            "source_url": "https://dataspace.copernicus.eu/",
            "version": "2.2.4-morpho1",
            "coverage": "99 муниципальных образований (55 РО + 44 КК)",
            "license": "Copernicus DEM License / CC BY 4.0",
            "resolution": "30 × 30 м (Albers Equal Area Conic), веб-тайлы z6–z10",
            "method": "Уклон и экспозиция по Horn (1981), порог плоских < 1,0°, TRI по Riley (1999) в окне 3×3, локальный перепад 5×5; водные поверхности WorldCover исключены.",
            "limitations": "Качество производных зависит от исходного DSM; веб-тайлы z6–z10 носят обзорный характер.",
            "updated_at": "2026-12-03",
        },
        {
            "id": "topographic_contours",
            "name": "Векторные горизонтали и отметки высот",
            "source": "Производные от Copernicus DEM GLO-30",
            "source_url": "https://registry.opendata.aws/copernicus-dem/",
            "version": "2.2.5-topo1",
            "coverage": "Ростовская область и Краснодарский край",
            "license": "Copernicus DEM License",
            "resolution": "Векторные тайлы MVT v2.1 z8–z12 (10, 20, 50, 100, 200 м)",
            "method": "Извлечение изолиний по буферизованным сеткам исходного DEM с сохранением топологии и NoData; отметки DSM без вымышленных названий вершин.",
            "limitations": "Не является официальной государственной топографической картой.",
            "updated_at": "2026-12-03",
        },
        {
            "id": "basemap_esri",
            "name": "Базовые картографические подложки (Light / Dark Gray)",
            "source": "Esri, DeLorme, NAVTEQ",
            "source_url": "https://www.esri.com/",
            "version": "World Light/Dark Gray Base",
            "coverage": "Глобальное покрытие",
            "license": "Esri Master License Agreement (обязательная атрибуция)",
            "resolution": "Веб-тайлы z0–z16",
            "method": "Используется как фоновая подложка с обязательной атрибуцией и поддержкой CORS для экспорта карт.",
            "limitations": "Внешний сервис; при отсутствии сети подложка не загружается.",
            "updated_at": "2026-12-03",
        },
        {
            "id": "sentinel2_l2a_pilot_2025",
            "name": "Sentinel-2 Level-2A · пилотные мультиспектральные наблюдения",
            "source": "Copernicus Sentinel data 2025 через Earth Search / Element 84",
            "source_url": "https://earth-search.aws.element84.com/v1",
            "version": "sentinel-pilot-2025-v4",
            "coverage": "Два участка по 104,86 км² внутри Ростовской области и Краснодарского края; по три отдельные даты 2025 года",
            "license": "Copernicus Sentinel Data Terms and Conditions; атрибуция Copernicus Sentinel data 2025",
            "resolution": "Исходные B02/B03/B04/B08 — 10 м; B11/B12/SCL и численная сетка пилота — 20 м",
            "method": "L2A surface reflectance, проверка BOA offset, SCL 2/4/5/6, билинейная передискретизация спектральных каналов и nearest-neighbor SCL; NDVI, NDWI McFeeters, NDBI, MNDWI, NDMI по численным отражательным способностям.",
            "limitations": "Наблюдения не являются полной картой регионов или сезонными композитами. NDVI не измеряет урожайность, NDWI не гарантирует класс воды, NDBI не является точной картой застройки. Облака и границы участка дают NoData.",
            "updated_at": "2026-12-05",
        },
    ])
    return {
        "version": "2.3.1",
        "datasets": datasets,
        "algorithms": [
            {"name": "Геодезические расстояния и азимуты", "method": "Обратная задача на эллипсоиде WGS84 по формуле Винсенти."},
            {"name": "Площади и буферные зоны", "method": "Буферы — локальная азимутальная равнопромежуточная проекция (AEQD от центроида); площади — равновеликая коническая проекция Альберса и ауталическая сфера WGS84."},
            {"name": "Зональный растровый анализ", "method": "Декодирование численных Terrarium PNG и категориальных WorldCover PNG с широтным взвешиванием площади пикселей cos²(lat)."},
            {"name": "DSM vs DTM", "method": "Copernicus GLO-30 является цифровой моделью поверхности (DSM), поэтому в залесённых и застроенных районах высоты включают кроны деревьев и здания."},
            {"name": "Индексы Sentinel-2 L2A", "method": "NDVI=(B08−B04)/(B08+B04); NDWI McFeeters=(B03−B08)/(B03+B08); NDBI=(B11−B08)/(B11+B08); MNDWI=(B03−B11)/(B03+B11); NDMI=(B08−B11)/(B08+B11). Используется поверхностная отражательная способность после атмосферной коррекции; пропуски и почти нулевой знаменатель дают NoData."},
        ],
    }
