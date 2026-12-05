# Географические данные, лицензии и обработка (GeoAtlas 3.0 RC)

## 1. Реестр источников данных и лицензий

| Набор | Охват и формат | Лицензия и атрибуция | Статус в production-образе |
| --- | --- | --- | --- |
| **OpenStreetMap** (границы МО, реки, водоёмы, НП, центры) | Ростовская обл. (55 МО), Краснодарский край (44 МО); Shapefile / gzip GeoJSON | **ODbL 1.0** (`© OpenStreetMap contributors`) | **Включён**, проверен |
| **БДМО Росстата / «Если быть точным»** | 12 исторических и паспортных показателей за 2006–2025 гг. | **CC BY 4.0** (обязательная ссылка на источник и год) | **Включён**, проверен (`warn` по 1 пропуску РО 2025) |
| **Copernicus DEM GLO-30 Public** | DEM (Terrarium RGB `z6–z11`), уклоны, экспозиция, TRI, отмывка (`z6–z10`), горизонтали MVT (`z8–z12`) | **Copernicus DEM License** (обязательное уведомление DLR / Airbus / ESA) | **Включён** при сборке из GitHub Releases `dem-v1` (10 MBTiles) и `topo-v1` (2 MBTiles) |
| **ESA WorldCover 2020/2021** | Муниципальные сводки (`v100`/`v200`) и тайлы `worldcover_tiles.mbtiles` (10 м исходная, nearest-neighbor) | **CC BY 4.0** (`© ESA WorldCover project`) | **Включён**, проверен |
| **Sentinel-2 Level-2A (Earth Search COG)** | Два пилотных квадрата 104,86 км² (Ростовская обл. и Краснодарский край), 3 даты 2025 г., 20 м сетка | **Copernicus Sentinel Data Terms** (`Copernicus Sentinel data 2025`) | **Включён** из Release `sentinel-v1` (6 `.npz` с SHA-256) |
| **Базовые подложки Esri / CARTO** | Веб-тайлы фоновых карт (Light / Dark Gray, Voyager) | Соглашения Esri / CARTO (атрибуция в картах и экспортах сохраняется) | Внешний тайл-сервис |
| **HydroSHEDS v1 (HydroBASINS v1.c / HydroRIVERS v1.0)** | Европейская выборка уровня 6 (~500 м / 15″) для 80 бассейнов и 30 523 речных участков | **HydroSHEDS v1 License Agreement** (запрещает публичную редистрибуцию без передачи EULA) | **Исключён из Git и GHCR**; опциональный локальный том оператора |
| **Карта России (архивная GADM 4.1 / OSM)** | `Py_Geo/shape/russia/gadm41_RUS_1.*`, `public/maps/russia_*` | Требует раздельной юридической сверки GADM/OSM (`license_status: requires_review`) | **Отключён** (`RUSSIA_MAP_ENABLED=False`), HTTP `503`, в публичном UI не упоминается |

## 2. Конвейер воспроизводимой подготовки данных

```mermaid
flowchart LR
    Src["Исходные источники<br/>(OSM, Росстат, Copernicus DEM, WorldCover, Earth Search L2A, HydroSHEDS)"]
    ETL["Скрипты подготовки scripts/<br/>(EPSG:4326 -> AEA / EPSG:3857,<br/>Horn slope, TRI, nearest-neighbor WorldCover,<br/>STAC BOA-проверка S2)"]
    Man["Манифесты с SHA-256<br/>terrain_manifest.json (10)<br/>topo_manifest.json (2)<br/>sentinel_manifest.json (6)"]
    GH["GitHub Releases + CI Smoke<br/>dem-v1, topo-v1, sentinel-v1<br/>(без перекачки в Git)"]
    HydroPol["Локальный пилот HydroSHEDS<br/>(hydro_local_v1.json.gz, 2 133 274 Б,<br/>вне Git/GHCR до решения по лицензии)"]

    Src --> ETL --> Man --> GH
    Src -. "только локально" .-> HydroPol
```

## 3. Проверенные контрольные суммы и целостность

- Ресурсы рельефа (`scripts/terrain_manifest.json`, релиз `dem-v1`): **10** MBTiles для Ростовской области и Краснодарского края (`dem`, `slope`, `aspect`, `tri`, `relief`), каждый с подтверждённым SHA-256.
- Векторные горизонтали (`scripts/topo_manifest.json`, релиз `topo-v1`): **2** MBTiles (`rostov_contours.mbtiles`, `krasnodar_contours.mbtiles`, MVT v2.1 `z8–z12`).
- Спутниковый пилот (`scripts/sentinel_manifest.json`, релиз `sentinel-v1`): **6** `.npz` массивов (весна/лето/осень 2025 по двум регионам, `512×512`, 20 м UTM).
- Полигоны муниципалитетов отдаются через `/api/analytics/geometry` из облегчённых наборов OSM по ОКТМО (`ODbL 1.0`) с `ETag` и кэшированием, а исходные архивы `Py_Geo/` исключены из production Docker-образа через `.dockerignore`. Экспериментальные регионы (Адыгея, Волгоградская, Астраханская области, Ставропольский край) и карта России заблокированы на всех входах (`HTTP 503`) и не включены в образ.
