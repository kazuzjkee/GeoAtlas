# GeoAtlas 3.6.0 — Performance Benchmark & SQLite Optimization

**Дата измерений:** 13.12.2026
**Стенд:** `AMD Ryzen 7 9800X3D` (8 ядер / 16 потоков), `61.6 GB RAM`, Windows, Python `3.11.18`
**Конфигурация сервера:** изолированный однопроцессный `uvicorn` (`--workers 1`, loopback `127.0.0.1`), режим SQLite `WAL`, временные каталоги `GEOATLAS_DATA_DIR` и `DUEL_DATA_DIR`.

> Все замеры проведены одним и тем же воспроизводимым сценарием (`%TEMP%\geoatlas_perf_suite.py`: прогрев `5 VU` + уровни `10, 25, 50, 100, 200 VU` по 29 маршрутам платформы + тест конкуренции на 20 потоках с живым бэкапом SQLite). Сравнительные замеры не запускались на production.

## 1. Выявленные узкие места (Этап 2) и выполненные оптимизации (Этап 5)

1. **Глобальная блокировка SQLite на чтениях (`db.py`, `education_store.py`):**
   - **Проблема:** `db._lock` и транзакции `BEGIN IMMEDIATE` в `education_store.py` сериализовали даже чисто читающие запросы, искусственно ограничивая параллелизм (~`159.8%` CPU при нескольких воркер-потоках FastAPI anyio) и вызывая утечку незакрытых соединений в ряде функций без `try/finally`, а также потерю `PRAGMA synchronous=NORMAL` в `_conn()`.
   - **Решение:** введён lock-free контекстный менеджер `_read_conn()` в `db.py` и `education_store.py`; `PRAGMA synchronous=NORMAL` и `PRAGMA temp_store=MEMORY` вынесены в `_conn()`; функции записи переведены на `BEGIN IMMEDIATE` + гарантированное закрытие `conn.close()`.
2. **Недостающие индексы SQLite (миграция `v9` — `3.6.0_perf_indexes`):**
   - Добавлены индексы `idx_user_sessions_time`, `idx_telemetry_created_type` и (при наличии нужных колонок) `idx_results_leaderboard`.
   - По `EXPLAIN QUERY PLAN` подтверждено устранение полных сканирований (`SCAN results`, `SCAN telemetry_events`, `SCAN user_sessions`) и сортировок `TEMP B-TREE`.
3. **Кэширование шаблонов, геоданных и метаданных (`server.py`, `geo_statistics.py`, `routers/studio.py`, `terrain.py`, `lab_engine.py`):**
   - Кэширование HTML-страниц (`index.html`, `auth.html`, `dictionary`, `analytics`, `maps3d`), байтов геометрии `/api/analytics/geometry` с `ETag`, JSON профилей и `land_cover_summary.json`, mtime-зависимый LRU-кэш `_render_cached_dynamic_map_html` в `render_dynamic_map_response` (исключающий повторные regex по `2.2 МБ` HTML карты при каждом открытии).
   - Потокобезопасный ограниченный LRU-кэш `_PUBLISHED_CACHE` (`maxsize=128`) в `geo_statistics.published()` с инвалидацией по `max(event_id)` и явным сбросом при `publish()`/`rollback()`.
   - Перенос `upload_map` и `import_csv` на `run_in_threadpool`; переиспользование потоко-локальных read-only соединений MBTiles в `terrain.py` с проверкой `(size, mtime_ns)`; ограничение `REGION_DATA_CACHE` (16 элементов) и `_MUNI_GEOM_CACHE` (8 элементов) во избежание неограниченного роста RAM.
   - Версионируемая инвалидация кэшей `_get_cached_teachers` и `_get_cached_branding` (`TEACHERS_CACHE_VERSION` / `BRANDING_CACHE_VERSION` в `db.py`).
4. **Сетевое сжатие ответа:**
   - Включён `GZipMiddleware(minimum_size=1024, compresslevel=4)` (уменьшенный до `4` после анализа накладных расходов уровня `9` в После-бенчмарке).

## 2. Сводная таблица До vs После

| Нагрузка | RPS До | RPS После | Изменение RPS | Avg (мс) До → После | P50 (мс) До → После | P95 (мс) До → После | P99 (мс) До → После | CPU % До → После | Peak RAM (МБ) До → После | Ошибки `5xx` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **10 VU** | `165.3` | **`210.1`** | **+27.1%** | `58.8 → 46.4` | `32.1 → 24.5` | `206.2 → 173.4` | `289.4 → 350.2` | `146.5 → 455.3%` | `285.5 → 273.4` | `0 / 0` |
| **25 VU** | `161.5` | **`172.0`** | **+6.5%** | `151.9 → 141.8` | `80.0 → 96.9` | `515.7 → 421.5` | `776.9 → 633.9` | `159.8 → 367.6%` | `329.5 → 295.3` | `0 / 0` |
| **50 VU** | `147.7` | `126.8*` | `-14.1%` | `327.8 → 384.0` | `225.3 → 276.9` | `953.2 → 1109.1` | `1561.6 → 1724.2` | `131.9 → 274.8%` | `347.7 → 258.5` | `0 / 0` |
| **100 VU** | `93.5` | `88.1*` | `-5.8%` | `1010.3 → 1077.3` | `722.0 → 756.3` | `2637.6 → 3221.1` | `4629.6 → 4796.7` | `83.7 → 181.9%` | `283.5 → 250.5` | `0 / 0` |
| **200 VU** | `156.8` | **`185.3`** | **+18.2%** | `1191.5 → 1026.9` | `1114.6 → 952.1` | `1950.7 → 1587.0` | `2301.8 → 2040.0` | `159.8 → 438.5%` | `366.1 → 464.2` | `0 / 0` |

*\*Все `422`-ответы в ходе прогона (`5–19` за уровень) относятся к штатному отклонению повторяющихся заголовков тестового набора при конкурентном `POST /api/admin/statistics/import`; HTTP `5xx` и ошибок SQLite `0`. В замере «После» работал `GZipMiddleware` со стандартным `compresslevel=9`; после анализа результатов он перенастроен на `compresslevel=4`.*

## 3. Проблемные эндпоинты (10 VU: До → После)

| Эндпоинт | Avg (мс) До → После | P95 (мс) До → После | Комментарий |
| --- | ---: | ---: | --- |
| `GET /api/admin/statistics` | `195.9 → 72.6` (**-63%**) | `286.8 → 144.6` (**-50%**) | Lock-free `_read_conn()` + кэш метаданных |
| `GET /api/passports/.../profile` | `74.3 → 27.2` (**-63%**) | `140.0 → 63.7` (**-55%**) | Кэширование JSON + `_PUBLISHED_CACHE` |
| `GET /api/auth/me` | `52.3 → 21.5` (**-59%**) | `117.7 → 37.2` (**-68%**) | Снятие `db._lock` с проверки сессии |
| `GET /api/education/assignments` | `57.9 → 30.1` (**-48%**) | `137.6 → 48.3` (**-65%**) | `education_store._read_conn()` без `BEGIN IMMEDIATE` |
| `POST /api/admin/statistics/import` | `134.0 → 39.6` (**-70%**) | `204.4 → 69.8` (**-66%**) | Снижение конкуренции за SQLite-блокировку |
| `POST /api/practicum/submit` | `176.9 → 91.1` (**-48%**) | `306.1 → 156.6` (**-49%**) | `PRAGMA synchronous=NORMAL` + быстрый commit |
| `POST /api/telemetry/event` | `136.9 → 57.5` (**-58%**) | `200.1 → 114.8` (**-43%**) | `PRAGMA synchronous=NORMAL` |
| `GET /` | `80.2 → 56.0` (**-30%**) | `142.2 → 94.1` (**-34%**) | Кэширование `index.html` и шаблонного рендера |
| `GET /map/rostov` (2,2 МБ HTML) | `173.9 → 339.7` | `289.4 → 529.0` | Эффект `compresslevel=9` по loopback; снижен до `4` |

На уровне **100 VU**: `GET /api/admin/statistics` P95 улучшился с `4355.9` до `1619.6 мс`, `GET /help` — с `3777.3` до `2083.3 мс`, `GET /map/rostov` — с `4197.2` до `3058.1 мс`, `GET /api/auth/me` — с `2414.9` до `1991.9 мс`.

## 4. Стресс-тест конкуренции SQLite и проверка утечек

- **20-поточный конкурентный шторм (чтение + запись + живой `scripts/backup_sqlite.py`):**
  - Длительность До → После: `0.89 с → 0.74 с`.
  - Ошибок блокировки SQLite (`database is locked`): `0`.
  - `PRAGMA integrity_check`: `ok`; `PRAGMA foreign_key_check`: `[]`.
- **Anti-leak аудит:** устранены незакрытые соединения `sqlite3.Connection`, ограничены кэши геометрий/рейтинга/rate-limit, подтверждена отмена фоновых `DuelRoom._countdown_task` в `lifespan()` и прерывание `fetch` по `AbortController` в `public/remote-sensing.js`.
