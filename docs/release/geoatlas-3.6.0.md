# GeoAtlas 3.6.0 — Release Notes (Production Stability & Reliability)

**Дата релиза:** 13.12.2026
**Предыдущий релиз:** `GeoAtlas 3.5.0` (`b290d20e621b3c70d3005748451db3edb630775d`)
**Ветка:** `main`

> GeoAtlas `3.6.0` — финальное предзащитное техническое обновление, направленное на повышение стабильности, конкурентной производительности, информационной безопасности и надёжности эксплуатации в университетской среде ЮФУ без добавления лишних модулей и без переработки дизайна главной страницы (`3.2`).

## 1. Организация работ (`/swarm`)

Задача выполнена с использованием нативного механизма Antigravity `/swarm` на общей ветке `main` (`workspace: "inherit"`) с непересекающимся владением файлами:
- **@performance:** оптимизация SQLite WAL/индексов/кэшей, профилирование и повторные нагрузочные испытания До/После (`db.py`, `education_store.py`, `geo_statistics.py`, `routers/studio.py`, `terrain.py`, `lab_engine.py`, `tests/test_performance_audit.py`).
- **@security:** закрытие уязвимостей импорта, XSS, обхода регистрации, RBAC, CSWSH и ограничений памяти (`map_manager.py`, `statistics_table.py`, `routers/laboratory.py`, `routers/education.py`, `admin.html`, `tests/test_security_audit.py`).
- **@reliability:** атомарные миграции, слои Docker/Compose, корректный клиентский cleanup, smoke-тесты и репетиция DR (`Dockerfile`, `docker-compose.yml`, `public/remote-sensing.js`, `tests/test_reliability_audit.py`).
- **@coordinator:** архитектурное разграничение, комплексная доработка `server.py`, устранение ошибки кросс-тестовой инвалидации кэша преподавателей/брендинга, итоговые проверки и документация.

## 2. Ключевые изменения по направлениям

### Производительность
- Вынесено чтение SQLite на lock-free `_read_conn()` (`db.py`, `education_store.py`); включены `PRAGMA synchronous=NORMAL` и `PRAGMA temp_store=MEMORY` в `_conn()`; закрыты все утечки подключений.
- Добавлена миграция **v9 (`3.6.0_perf_indexes`)**: `idx_user_sessions_time`, `idx_telemetry_created_type` и `idx_results_leaderboard`.
- Введены ограниченные потокобезопасные кэши (`_PUBLISHED_CACHE`, HTML/JSON/ETag кэши в `server.py`, `_render_cached_dynamic_map_html`, RO-пул MBTiles в `terrain.py`, bounded `REGION_DATA_CACHE` и `_MUNI_GEOM_CACHE`), версионированная мгновенная инвалидация `TEACHERS_CACHE_VERSION` / `BRANDING_CACHE_VERSION`, `run_in_threadpool` для загрузок карт/CSV и `GZipMiddleware(minimum_size=1024, compresslevel=4)`.
- **Результаты До → После:** `10 VU`: `165.3 → 210.1 RPS` (+27.1%, P95 `206.2 → 173.4 мс`); `25 VU`: `161.5 → 172.0 RPS` (P95 `515.7 → 421.5 мс`); `200 VU`: `156.8 → 185.3 RPS` (+18.2%, P95 `1950.7 → 1587.0 мс`); `GET /api/admin/statistics` на 10 VU ускорился со `195.9` до `72.6 мс` (-63%). 20-поточный стресс SQLite + живой бэкап: `0.74 с`, `0` ошибок блокировки.

### Безопасность
- Устранены Stored XSS в `/admin` и динамических картах (`_safe_inline_json`), обход регистрации/согласий 152-ФЗ в `/api/auth/send-code`, краш Basic Auth (`500 → 403`) в `/api/laboratory/projects*`, CSV- и XML-инъекции при экспорте.
- Добавлена проверка `Origin` на WebSocket-дуэлях (`/ws/duel/{room_id}/{player_id}`, закрытие `4403`), потоковый лимит фактических распакованных байтов ZIP/XLSX (`map_manager.py`, `statistics_table.py`), откат файлов при сбое `publish()`, ограниченные словари rate limit (`login:{ip}:{identifier}`) и привязка `chart.js@4.4.3`, расширены директивы CSP и CORS.

### Надёжность, Docker и DR
- Раннер миграций в `db.py` переведён с автокоммитного `executescript()` на пошаговый транзакционный `_exec_sql_statements()` с откатом при сбое.
- Добавлены `GET /api/health/live` (liveness без БД), graceful-закрытие активных комнат и таймеров `DuelRoom` в `lifespan()`, откат кода подтверждения при отказе SMTP, устойчивый разбор `backup_status()` и корректный `get_lab_stats()` (`projects_7d`, `unique_users`).
- Перестроены слои `Dockerfile` с сохранением кэша `pip` при смене `VCS_REF`/`BUILD_DATE` (время повторной сборки: **`75.35 с → 2.64 с`**, холодный старт: **`1.86 с → 1.16 с`**), настроены `init: true`, `stop_grace_period: 25s` и ротация логов в `docker-compose.yml`, обновлён ключ Service Worker на `geoatlas-public-v26`.

## 3. Результаты проверки релиза 3.6.0

- **Полный `pytest` (Python `3.11.18`, изолированный стенд):** `305 passed, 132 skipped, 2 warnings in 124.20s` (`0 failed`).
- **Аудит пропущенных тестов (`132 skipped`):**
  - `128` — опциональные браузерные сценарии Playwright (требующие выделенного live-сервера с `GEOATLAS_BROWSER_URL`);
  - `4` — офлайн-конвейер исходных архивов Copernicus DEM (`tests/test_terrain_etl.py`, сырые архивы не хранятся в Git/Docker).
  - Необоснованных или скрытых пропусков: `0`.
- **Изолированные Playwright E2E-проверки (6 ключевых сьютов, Chromium):** `24 passed` за `219.18 с`.
- **Живая браузерная приёмка (`/browser`):** проверены главная `3.2` (слайд-шоу, темы, мобильная ширина `390 px`, футер), `/register`, `/login`, `/map/rostov` (автогидрография), `/analytics`, `/studio`, `/laboratory`, `/help` и `/admin` (`app_version = 3.6.0`, `0` ошибок JS-консоли).
- **Качество геоданных (`scripts/check_geodata_quality.py`):** `total=9, pass=8, warn=1` (подтверждённый реальный пропуск `preschool_places` 2025 г. у МО `34.8014002`), `fail=0`.
- **Docker & DR (`geoatlas:stage5b-360`):** `scripts/docker_smoke.py --require-terrain --require-sentinel` **PASSED**, 16-шаговая DR-репетиция — **100% паритет SHA-256**.

Подробности и эксплуатационные инструкции: [docs/production-readiness.md](../production-readiness.md), [docs/performance-benchmark.md](../performance-benchmark.md), [docs/security-validation.md](../security-validation.md), [docs/disaster-recovery.md](../disaster-recovery.md), [docs/operations.md](../operations.md).
