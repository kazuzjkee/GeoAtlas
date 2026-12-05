# Лицензионный аудит геоданных, ПО и медиаресурсов (GeoAtlas 3.0.0-rc2)

Аудит охватывает публичный Git-репозиторий (`main`), историю Git, GitHub Releases (`dem-v1`, `topo-v1`, `sentinel-v1`), образ GHCR, веб-API (`/api/*`, `/public/maps/*`) и экспорты PNG/PDF/CSV/GeoJSON. Подробный текст уведомлений вынесен в [../../THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).

## 1. Аудит картографических, статистических и медиаресурсов

| Ресурс | Наличие в Git / GHCR / Web-API | Лицензия | Выявленное состояние и план устранения |
| --- | --- | --- | --- |
| **GADM 4.1 (`gadm41_RUS_1.*`)** | Присутствует в ветке `main` (`Py_Geo/shape/russia/`) и в истории Git; **исключён из GHCR** (`.dockerignore`), закрыт в Web-API (`503`) | Некоммерческая лицензия GADM (запрещает коммерческое использование/перераспространение без разрешения) | **Несовместим с неограниченной публичной редистрибуцией.** Историю Git не переписывать самостоятельно. **План владельцу:** перевести репозиторий в private или согласованно удалить `Py_Geo/shape/russia/` в новом коммите (либо очистить историю `git filter-repo` отдельно после бэкапа) и заменить архивный контур РФ на данные из открытого/официального источника |
| **OpenStreetMap** | В Git (`public/maps/*.geojson.gz`, метаданные), в GHCR, в Web-API/экспортах | **ODbL 1.0** (`© OpenStreetMap contributors`) | **Соответствует** при сохранении атрибуции ODbL 1.0 (проверена в картах, `/licenses`, `/methodology` и экспортах PNG/PDF) |
| **Natural Earth** | На главной странице упоминался как перспектива глобального слоя; файлы Natural Earth в репозитории не распространяются | Public Domain (внешняя ссылка) | Нарушений нет |
| **HydroSHEDS v1 (HydroBASINS v1.c / HydroRIVERS v1.0)** | **Исключён из Git и GHCR** (`geodata/hydrology/hydro_local_v1.json.gz` только локально); отключён на production | **HydroSHEDS v1 License Agreement** (редистрибуция требует EULA для конечных пользователей) | **Оставлен отключённым на production.** Не публиковать в Releases до правового подтверждения и включения текста EULA для пользователей |
| **Copernicus DEM GLO-30** | В Releases `dem-v1` (10 MBTiles) и `topo-v1` (2 MBTiles), в GHCR и `/api/terrain/*` | Copernicus DEM License | **Соответствует** при обязательном уведомлении DLR / Airbus / ESA (включено в манифесты, UI и экспорты) |
| **Sentinel-2 L2A** | В Release `sentinel-v1` (6 `.npz`), в GHCR и `/api/remote-sensing/*` | Copernicus Sentinel Data Terms | **Соответствует** с атрибуцией `Copernicus Sentinel data 2025` |
| **ESA WorldCover 2020/2021** | `worldcover_tiles.mbtiles`, `land_cover_summary.json` | **CC BY 4.0** | **Соответствует** |
| **БДМО Росстата / «Если быть точным»** | `rostov_passports.json`, `krasnodar_passports.json` | **CC BY 4.0** | **Соответствует** при сохранении DOI/ссылок в `/methodology` и экспортах |
| **Esri / CARTO подложки** | Внешние тайлы в UI (CARTO ключ скрыт серверным прокси `/api/tiles/carto`) | Esri Master License Agreement / CARTO Terms | **Соответствует**; обязательная атрибуция сохранена в Leaflet/MapLibre и в экспортах |
| **Символика ЮФУ (`public/images/logo-sfedu*.png`)** | В Git, GHCR, UI шапки/подвала | Исключительное право / брендбук ФГАОУ ВО ЮФУ (ст. 1473, 1477 ГК РФ) | При публичном размещении вне контура университета и распространении образа требуется согласие/подтверждение ЮФУ в рамках ВКР |

## 2. Зависимости Python и JavaScript
- Python (`requirements.txt`): FastAPI (MIT), OpenTelemetry API (Apache-2.0), Uvicorn (BSD-3-Clause), NumPy (BSD-3-Clause), GeoPandas (BSD-3-Clause), Shapely (BSD-3-Clause), Folium (MIT), Pydantic (MIT), python-dotenv (BSD-3-Clause), cryptography (Apache-2.0 / BSD), Pillow (HPND).
- JavaScript (CDN): Leaflet (BSD-2-Clause), MapLibre GL JS (BSD-3-Clause), Chart.js (MIT), html2pdf.js (MIT). Все лицензии совместимы с образовательным использованием.

## 3. План пошагового устранения архивных файлов GADM и контроля HydroSHEDS

1. **HydroSHEDS v1 (`/hydrology`):** остаётся отключённым (`GEOATLAS_HYDROLOGY_ENABLED=0`), не включается в Git и GHCR. Активируется оператором только после юридического согласования условий `HydroSHEDS v1 License Agreement` для конечных пользователей.
2. **Архивные файлы GADM 4.1 (`Py_Geo/shape/russia/gadm41_RUS_1.*`):**
   - Не переписывать историю Git автоматически во время текущей разработки.
   - **Шаг 1 (после утверждения владельца репозитория):** удалить `Py_Geo/shape/russia/gadm41_RUS_1.*` отдельным коммитом из ветки `main` и заменить при необходимости на открытый/официальный источник с совместимой лицензией.
   - **Шаг 2 (при публикации открытого репозитория вне закрытого контура):** создать согласованную резервную копию репозитория и выполнить отдельную очистку истории (`git filter-repo --path Py_Geo/shape/russia --invert-paths`) или перевести репозиторий в private.
