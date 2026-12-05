# Результаты тестирования и нагрузки (GeoAtlas 3.0 RC)

Среда выполнения: **Python 3.11.18** (изолированное окружение, временные каталоги БД `GEOATLAS_DATA_DIR`, без обращения к рабочей БД production). Пропущенные (`skipped`) тесты в общем прогоне относятся исключительно к opt-in браузерным тестам Playwright и опциональным локальным архивам и **не учитываются как пройденные**.

## 1. Сводка проверок (Python 3.11.18)

| Уровень проверки | Команда / инструмент | Результат |
| --- | --- | --- |
| Модульные и API-тесты | `python -m pytest -v --tb=short` | **239 passed, 85 skipped, 2 warnings** (сторонние Starlette и `sentinel_runtime`) |
| RC-приёмка в реальном браузере | `tests/test_release_rc_browser.py` + `tests/test_atlases_browser.py` + `tests/test_landing_browser.py` (Chromium Playwright, `:8787`, `service_workers="block"`) | **10 passed** суммарно (`test_release_rc_browser` + `test_atlases_browser`: `2 passed`; `test_landing_browser`: `8 passed` на `320–2560 px`, 0 `pageerror`) |
| Целевые RC-тесты | `tests/test_release_rc.py tests/test_atlases.py tests/test_laboratory.py tests/test_russia_feature_flag.py` | **16 passed, 1 warning**: миграции `v1–v5` с сохранением данных и SQLite Backup API, лимиты ZIP/zip-bomb (`413`/`400`), блокировка карты России (`503`), многопоточное WAL-чтение, кэшированный зональный анализ |
| Синтаксис JS и импорт | `node --check public/hydrology.js`, `node --check public/atlases.js`, изолированный `import server` | **Пройдено** |
| Качество геоданных и SHA-256 | `python scripts/check_geodata_quality.py` + офлайн-проверка 12 MBTiles по `terrain_manifest.json` / `topo_manifest.json` | **`total=9, pass=8, warn=1, fail=0`** (известный пропуск `preschool_places` 2025 РО у 1 МО); 12/12 MBTiles SHA-256 и размер совпали |
| Конфигурация Docker | `docker compose config -q` + удалённый `Build and Publish Docker Image` | Локальный Docker Desktop daemon не запущен (`npipe` недоступен); сборка и `scripts/docker_smoke.py --require-terrain --require-sentinel` подтверждаются удалённым workflow |

## 2. Нагрузочное тестирование: «до» vs «после» оптимизаций (блок 2)

Инструмент: `scripts/load_test.py` против изолированного 1-воркерного `uvicorn` на локальном ПК (смешанный профиль: `/`, `/analytics`, `/atlases`, `/api/atlases`, `/api/methodology`, `/api/laboratory/spatial/buffer`, `/api/laboratory/spatial/analyze`).

| Ступень | Показатель | До (3.0, 5 мин, 32 204 запр.) | После RC (3 мин, 29 320 запр.) | Изменение |
| --- | --- | --- | --- | --- |
| **10 VUs** | RPS / Ошибки | `98,59 rps` / `0,0 %` | **`164,01 rps`** / `0,0 %` | **+66,4 %** |
| **10 VUs** | P50 / P95 / P99 | `65,81 / 442,62 / 536,76 мс` | **`41,04 / 247,54 / 305,48 мс`** | P95 **−44,1 %** |
| **10 VUs** | `/api/atlases` avg / `analyze` avg | `82,77 / 457,27 мс` | **`38,54 / 259,67 мс`** | −53,4 % / −43,2 % |
| **25 VUs** | RPS / Ошибки | `113,08 rps` / `0,0 %` | **`165,79 rps`** / `0,0 %` | **+46,6 %** |
| **25 VUs** | P50 / P95 / P99 | `93,84 / 643,99 / 799,87 мс` | **`84,32 / 393,93 / 445,59 мс`** | P95 **−38,8 %** |
| **25 VUs** | RAM peak | `355,5 МБ` | `355,1 МБ` | Стабильно |
| **50 VUs** | RPS / Ошибки | `109,42 rps` / `0,0 %` | **`157,24 rps`** / `0,0 %` | **+43,7 %** |
| **50 VUs** | P50 / P95 / P99 | `209,67 / 1414,52 / 1658,18 мс` | **`164,71 / 848,82 / 1091,67 мс`** | P95 **−40,0 %** |
| **50 VUs** | RAM peak | `376,9 МБ` | **`324,2 МБ`** | **−14,0 %** |

*Примечание:* результаты получены на локальном ПК разработки при 1 процессе Uvicorn и не являются гарантией SLA production-сервера. При 25–50 VUs ограничением остаётся CPU/GIL одного процесса на растеризации DEM/WorldCover и отдаче `index.html` (362 КБ).
