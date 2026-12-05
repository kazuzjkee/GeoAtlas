# Сторонние уведомления и лицензии (THIRD_PARTY_NOTICES)

В проекте **GeoAtlas** используются открытые пространственные, статистические и программные компоненты следующих правообладателей:

## 1. Картографические и статистические данные
- **OpenStreetMap:** © OpenStreetMap contributors. Данные распространяются по лицензии **ODbL 1.0** (<https://www.openstreetmap.org/copyright>). Используются муниципальные границы по ОКТМО, реки, водоёмы, населённые пункты и административные центры Ростовской области и Краснодарского края, а также базовая картография OSM.
- **Copernicus DEM GLO-30 Public:** © DLR e.V. 2010–2014 и © Airbus Defence and Space GmbH 2014–2018, предоставлено в рамках программы Copernicus Европейского Союза и ESA (AWS Open Data). Используется в качестве цифровой модели поверхности (DSM) для 3D-рельефа, морфометрии и векторных горизонталей.
- **Copernicus Sentinel-2 Level-2A:** Содержит модифицированные данные **Copernicus Sentinel data 2025**, полученные через Earth Search STAC (Element 84).
- **ESA WorldCover 2020 (v100) и 2021 (v200):** © ESA WorldCover project 2020/2021 / Contains modified Copernicus Sentinel data (2020, 2021) processed by ESA WorldCover consortium. Распространяется по лицензии **CC BY 4.0**.
- **БДМО Росстата / проект «Если быть точным»:** Показатели муниципальных образований за 2006–2025 гг., лицензия **CC BY 4.0** (<https://doi.org/10.48612/tochno/bdmo>).
- **Базовые тайлы карты:** Esri, DeLorme, NAVTEQ (World Light/Dark Gray Base, Esri Master License Agreement) и CARTO (<https://carto.com/attributions>).
- **HydroSHEDS v1 (HydroBASINS v1.c / HydroRIVERS v1.0):** © WWF / Lehner et al. (2008), Lehner & Grill (2013). Не распространяется в публичном репозитории Git и образе GHCR ввиду ограничений **HydroSHEDS v1 License Agreement**.
- **Архивный слой субъектов РФ (не включён в сборку и отключён на сервере):** `Py_Geo/shape/russia/gadm41_RUS_1.*` содержит исходники GADM 4.1 (некоммерческое использование, <https://gadm.org/>); не публикуются в образе и блокируются сервером (`HTTP 503`).

## 2. Программные библиотеки (Python и JavaScript)
- **Backend (Python):** FastAPI (MIT), OpenTelemetry API (Apache-2.0), Uvicorn (BSD-3-Clause), NumPy (BSD-3-Clause), GeoPandas (BSD-3-Clause), Shapely (BSD-3-Clause), Folium (MIT), Pydantic (MIT), python-dotenv (BSD-3-Clause), cryptography (Apache-2.0 / BSD-3-Clause), Pillow (HPND).
- **Frontend (JavaScript/CSS):** Leaflet (BSD-2-Clause), MapLibre GL JS (BSD-3-Clause), Chart.js (MIT), html2pdf.js (MIT), шрифты Inter / Plus Jakarta Sans / JetBrains Mono (SIL OFL 1.1).

## 3. Институциональная символика
- Графический знак и наименование Южного федерального университета (`public/images/logo-sfedu-*.png`) принадлежат ФГАОУ ВО «Южный федеральный университет». Использование при публичном развёртывании подлежит согласованию с уполномоченными структурами университета.
