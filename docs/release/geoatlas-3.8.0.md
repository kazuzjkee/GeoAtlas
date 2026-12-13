# GeoAtlas 3.8.0 — Final Integration & Engineering Quality

**Дата релиза:** 13.12.2026
**Базовый коммит:** `7925680f95f13a442a6861e90fc0e14720318162` (`GeoAtlas 3.6.0` + документация `3.7.0` + UI Polish + Folium Dark Theme Hotfix)
**Схема БД:** SQLite WAL, `schema_migrations v1–v10` (добавлена миграция №10 `3.8.0_technical_feedback`)
**Service Worker:** `geoatlas-public-v29`

## 1. Ключевые изменения

### P0 — Инженерная инфраструктура, CI/CD и Non-Root Docker
- **Единая сборка Docker в CI/CD (`.github/workflows/ci.yml`, `.github/workflows/docker-publish.yml`, [ci-cd.md](../ci-cd.md)):** устранена тройная пересборка образа на один коммит. В `docker-publish.yml` образ собирается один раз (`load: true`, `push: false`, кэш GHA и `actions/cache@v5` для `geodata/sentinel`), проверяется скриптом `scripts/docker_smoke.py --require-terrain --require-sentinel` по точному `IMAGE_ID`, после чего именно проверенный образ тегируется (`sha-<short>`, а `:main` — только при совпадении с актуальным `refs/heads/main`) и публикуется в GHCR с минимальными правами (`contents: read`, `packages: write`) и `concurrency`.
- **Быстрый путь для документации (`scripts/check_docs.py`):** добавлен внутренний job `classify` и валидатор `scripts/check_docs.py` (UTF-8, внутренние ссылки, секреты, fenced-блоки) с исключением runtime/тестовых ресурсов (`docs/imports/**`, `help_center.py`, `public/**`). Обязательные workflow `CI` и `Build and Publish Docker Image` всегда завершаются статусом `success` (без `paths-ignore`).
- **Playwright в CI:** добавлен обязательный job `playwright` в `ci.yml` (`test_landing_browser.py`, `test_navigation_browser.py`, `test_legal_browser.py`, `test_help_browser.py` с `MAIL_PROVIDER=mock` и загрузкой логов при падении) и расширенный workflow `.github/workflows/browser-extended.yml` (еженедельно + `workflow_dispatch`).
- **Non-Root контейнер и защита томов (`Dockerfile`, `docker-compose.yml`, `scripts/entrypoint_check.py`, `scripts/migrate_volume_permissions.py`):**
  - Контейнер работает от непривилегированного пользователя `USER 10001:10001` (`geoatlas`), `PYTHONDONTWRITEBYTECODE=1`, `read_only: true`, `tmpfs: /tmp:rw,noexec,nosuid,size=256m`, `cap_drop: [ALL]`, `no-new-privileges:true`.
  - Fail-closed проверка при старте (`scripts/entrypoint_check.py` и `db._assert_writable_data_paths()`): при обнаружении legacy-тома `0:0` или симлинков контейнер завершается с кодом `77` и явной инструкцией запуска безопасной утилиты `scripts/migrate_volume_permissions.py` (`lstat`, `followlinks=False`, `10001:10001`, `0750`/`0640`, запрет симлинков и `/app`).
  - Зафиксированы точные версии всех 14 зависимостей в `requirements.txt`.
  - Синхронизированы [operations.md](../operations.md) и [disaster-recovery.md](../disaster-recovery.md) с фактическим `docker-compose.yml`.

### P1 — Единый географический контекст и рабочее пространство
- **Валидируемый контекст (`GeoAtlasWorkspace.context` в `public/map-workspace.js`, [geographic-context.md](../geographic-context.md)):** единый контракт `resolve` / `save` / `buildUrl` / `getRecent` / `showContextBanner` с приоритетом `pinned (assignment/project) > URL > sessionStorage > localStorage > defaults`, TTL 30 дней и явным немолчаливым баннером при отключённом (`russia`, `adygey` и др.), устаревшем или недоступном контексте.
- **Сквозные переходы между модулями:** подключены переходы Карта / Паспорт (`quiz.js`) → Атлас во времени (`timeline.html`, `public/timeline.js`) → Map Studio (`studio.html`, `public/studio.js`), Аналитика (`analytics.html`, `public/analytics.js`) → Map Studio / Лаборатория (`public/laboratory.js`), 3D/Топо (`public/maps3d.js`) и ДЗЗ (`public/remote-sensing.js`) ↔ Лаборатория, а также явное пояснение ограничений для пользовательских карт (`public/user-map.js`). Исправлена гонка `AbortError` в `memo()` (`public/studio.js`) при быстрой смене региона и показателя.
- **Единый блок «Моё рабочее пространство · Продолжить работу» (`education.html`, `public/education.js`):** встроен в существующий `/education` поверх `/api/laboratory/projects`, заданий, групп, атласов и истории контекста (без дублирующего кабинета и лишних таблиц БД) с сохранением неизменяемости снимков Education.

### P2 — Доступность, Центр помощи и техническая обратная связь
- **Доступность и клавиатурная навигация (`public/a11y.js`, `public/design-system.css`, `public/nav.{js,css}`, [accessibility-validation.md](../accessibility-validation.md)):** вложенный стек focus-trap с возвратом фокуса, навигация по вкладкам `role="tablist"` (`ArrowLeft`/`ArrowRight`/`Home`/`End`), закрытие `#ga-more-menu` при уходе фокуса, улучшенный контраст тёмной темы (`--ga-success`, `--ga-warning`, `--ga-danger`), сохранённая высота шапки `65px` и отсутствие горизонтального переполнения на `320–2560 px`.
- **Центр помощи (`help_center.py`, `help.html`, `public/help.{js,css}`):** поддержка deep-link `/help?topic=`, `?q=`, `#<id|alias>`, кнопка копирования ссылки, фокус заголовка + live-объявления, клавиатурная навигация лайтбокса (`Escape`, `ArrowLeft`/`ArrowRight`, `Home`/`End`, возврат фокуса) при сохранении точного числа карточек (`17/17/18/21`).
- **Техническая обратная связь («Сообщить о проблеме»):** миграция №10 `technical_feedback` (`db.py`), API `/api/feedback/meta`, `POST /api/feedback`, `GET /api/feedback/my`, `GET/PATCH /api/admin/technical-feedback` (`legal_store.py`, `routers/legal.py`), 7 категорий, 4 статуса (`new`, `in_review`, `resolved`, `closed`) с историей обработки `history_json`, редактируемые безопасные метаданные (`module`, `app_version`, `region`, `category`) без автоматического сбора ПДн/cookies/токенов, модалка из меню/футера/справки и таблица разбора в `/admin` (`tab-legal-compliance`) с сохранением 149-ФЗ `content_reports`.

## 2. Сопоставимый нагрузочный тест `GZip=9` vs `GZip=4`

Замеры выполнены на изолированном одноворкерном `uvicorn` (`SQLite WAL`, `scripts/load_test.py --users 50,100,200 --duration 8.0`, переменная `GEOATLAS_GZIP_LEVEL`):

| Режим | 50 VU (RPS / P50 / P95 / CPU / RAM) | 100 VU (RPS / P50 / P95 / CPU / RAM) | 200 VU (RPS / P50 / P95 / CPU / RAM) |
| --- | --- | --- | --- |
| **`GZip=9`** | `43.55` / `607.12 мс` / `4953.54 мс` / `159.7%` / `974.5 МБ` (`0 err`) | `53.40` / `1660.36 мс` / `4523.74 мс` / `129.8%` / `318.9 МБ` (`0 err`) | `52.11` / `2912.91 мс` / `5924.28 мс` / `139.0%` / `459.6 МБ` (`0 err`) |
| **`GZip=4`** | `43.79` / `552.37 мс` / `4317.43 мс` / `145.5%` / `385.5 МБ` (`0 err`) | `53.35` / `1608.53 мс` / `4525.20 мс` / `121.1%` / `298.9 МБ` (`0 err`) | `50.47` / `3039.19 мс` / `5925.76 мс` / `116.0%` / `320.0 МБ` (`1 err`) |

**Вывод:** `GZip=4` снижает нагрузку на CPU на `8.7–23.0 п.п.`, снижает пик RAM и ускоряет `P50/P95` при 50 VU на `9–13%`; на 100–200 VU основным ограничителем остаётся одноворкерный Python GIL на пространственных расчётах.

## 3. Результаты проверок

- **Полный `pytest -v --tb=short` (Python 3.11.18, изолированный `%TEMP%`):** **`326 passed, 132 skipped, 2 warnings`** за `127.80 с` (`0 failed`).
- **Расширенный Playwright-прогон (все 25 файлов `tests/*_browser.py`, 128 тестов):** **`123 passed`**, `2 skipped` (отключённый по лицензии `HydroSHEDS` и условный пропуск), `3` environment-specific (админский `GEOATLAS_BROWSER_USER` для `test_stage1_browser.py` и локальный растр Sentinel в `test_remote_sensing_browser.py`), `0` UI-регрессий.
- **Живая браузерная приёмка (`browser` subagent, `http://127.0.0.1:8182`):** `PASS` по всем 4 блокам (главная `3.2` + `features-bento` + слайд-шоу + Dark + `390x844`; сквозной переход Карта → Аналитика → Атлас во времени → Map Studio → сохранение → `/education` «Продолжить работу»; баннер отключённого региона `/studio?region=russia`; deep-link `/help?topic=studio` + отправка «Сообщить о проблеме» → обработка в `/admin` `new → in_review → resolved` с историей из 3 записей; `0` ошибок консоли JS).
- **Статика, схемы и данные:** `node --check` (15 JS-файлов — OK), YAML-проверка 5 workflow — OK, `scripts/check_docs.py` — `0 issues`, `scripts/check_geodata_quality.py` — `8 pass, 1 warn, 0 fail` (сохранён реальный пропуск `preschool_places` 2025 г. у 1 МО Ростовской области), `docker compose config -q` — OK, SQLite `PRAGMA integrity_check=ok`, `foreign_key_check=[]`, `schema_migrations=[1..10]`.
- **Docker:** локальный Docker Desktop daemon на Windows во время локальной проверки был остановлен; сборка `linux/amd64`, проверка `USER 10001:10001`, `--read-only`, fail-closed `exit 77` на томе `0:0`, восстановление через `migrate_volume_permissions.py` и `docker_smoke.py --require-terrain --require-sentinel` выполняются и проверяются в GitHub Actions `Build and Publish Docker Image`. Production не обновлялся.
