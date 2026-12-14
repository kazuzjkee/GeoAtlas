# GeoAtlas Session Checkpoint

## GeoAtlas 3.9.0 — UX Refinement, Product Simplification & Safe Portainer Non-Root Migration (14.12.2026)

- **Этап P0 (опубликован `7fa574c`, CI `49194054022`, Docker/GHCR `49194053987`):** устранён блокер `exit 77` для legacy `0:0` volumes через Portainer Web UI без SSH (`scripts/migrate_volume_permissions.py` с двухфазной предвалидацией, `--require-existing-db`, `--backup-first`, `--verify-nonroot`, opt-in `volume_migrator` в `docker-compose.yml`, 11-шаговая Docker-репетиция `29.9.3`).
- **Этапы P1–P4 (выполнены):** проведён живой UX-аудит 5 ролей + инструментальные замеры До/После, подготовлены `docs/feature-review.md` (20 модулей) и `docs/ux-review.md`. Декомпозирован `index.html` (`8 167` → ~460 строк + `public/landing.css` + `public/landing.js`), удалены 5 синтетических/демо-блоков, внедрена 6-слайдовая адаптивная презентация (`0` переполнений на 12 настольных/ультрашироких разрешениях `1024×600`..`3840×2160`, 4 масштабах `80%–150%` и 3 мобильных/планшетных размерах), перегруппировано меню `#ga-more-menu` (5 целевых групп, 14 ссылок), исправлены `/maps3d`, `/laboratory`, `/studio` и `#edu-workspace-hub` в `/education`.
- **Этап P5 (завершён):** версия повышена до `3.9.0`, `sw.js` обновлён до `geoatlas-public-v30`, обновлена документация (`docs/release/geoatlas-3.9.0.md`, `docs/ux-review.md`, `docs/production-readiness.md`, `docs/task-progress.md`, `README.md`). Финальные проверки пройдены: `pytest` (Python `3.11.18`, изолированный `%TEMP%`) — **`328 passed, 134 skipped, 2 warnings` за `125.05 с` (`0 failed`)**, Playwright — `23/23` (`test_landing_browser.py` + `test_navigation_browser.py`) и `5/5` (`test_legal_browser.py`, `test_help_browser.py`, `test_ux_32_browser.py` auth/profile), `scripts/check_docs.py` (`87 files, 0 issues`), `scripts/check_geodata_quality.py` (`8 pass, 1 warn, 0 fail`), локальный `docker_smoke.py geoatlas:rc-390` — **PASSED**. Production автоматически не обновляется.

## GeoAtlas 3.9.0 — P0 Portainer Non-Root Volume Migration Fix (14.12.2026)

- **Задача P0 (завершена):** устранён блокер развёртывания `exit 77` при обновлении legacy `0:0` volumes через веб-интерфейс Portainer без SSH.
- **Изменения:** двухфазная предвалидация всех томов до любых изменений, `--require-existing-db` (защита от пустого нового volume, код `3`), `--backup-first` (SQLite Backup API + пробное восстановление до смены прав), `--verify-nonroot` (проверка от `10001:10001`) в `scripts/migrate_volume_permissions.py`; обновлённая диагностика в `scripts/entrypoint_check.py`; opt-in сервис `volume_migrator` (`profiles: [migrate]`, `network_mode: none`, без `privileged` и Docker socket) в `docker-compose.yml`; пошаговая инструкция Portainer без SSH в `docs/operations.md` и `docs/disaster-recovery.md`; +2 unit-теста в `tests/test_devops_380.py`.
- **Проверки:** `pytest tests/test_devops_380.py tests/test_operations.py tests/test_watch_ci.py` (`22 passed`), `scripts/check_docs.py` (`84 files, 0 issues`), `docker compose config -q` (OK), полная локальная Docker-репетиция `29.9.3` (legacy `0:0` v9 → `exit 77` → `--dry-run` → `--backup-first --verify-nonroot` → старт `10001:10001` с `--read-only` и `cap_drop: ALL`, миграция `v10`, сохранность аккаунтов/результатов/карт/статистики, запись, бэкап, `docker restart`, `integrity_check=ok`, `foreign_key_check=[]` — ALL 11 PASSED).
- **Далее:** push P0, контроль CI/GHCR через `scripts/watch_ci.ps1`, затем этапы P1–P5 (UX-ревизия, 6-слайдовая главная, декомпозиция `index.html`, навигация, 12+ разрешений, релиз `3.9.0`).

## GeoAtlas 3.8.0 — приёмка, 13.12.2026

- После отказа публикации bd4608f (23/25) исправлены переполнение шапки справки на 320 px, подготовка архивов рельефа на Linux и приоритет явного режима топографии над сохранённым слоем. [CI 0f43c8e](https://github.com/kazuzjkee/GeoAtlas/actions/runs/49149444981) прошёл, обязательный Playwright 25/25 без пропусков. Оба временных сервера остановлены.

- main, основная реализация 50a78d0, исправление канала Chromium f6202cf. У f6202cf Playwright упал в conftest до старта браузера, хотя Docker уже опубликовал тег. Не применять эти два образа.
- Добавлены зависимости TestClient для Playwright, проверка пропусков и запрет публикации до успеха обязательных jobs CI того же SHA. Исправлена передача года из аналитики, уточнена проверка слоя Sentinel. Расширен smoke с v9, WAL/SHM, сохранением пользователя и проверкой восстановления.
- Python 3.11.18 — 326 passed, 133 skipped, 2 warnings за 125,91 с. Локальный Playwright по последним результатам каждого сценария — 128 passed, 0 failed, 1 skipped (HydroSHEDS), включая 25 обязательных и новый тест передачи года. Проверены 15 JS, YAML, Compose, import server и 21 целевой тест. Качество данных — 8 pass, 1 warn, 0 fail.
- [Приёмка](../release/geoatlas-3.8.0.md) и [инструкция](../operations.md). Локальный Docker не получил базовый образ из-за DNS. Проверка legacy-тома прошла на кэшированной основе. Для подтверждения итогового образа сверять именно workflow CI и Build and Publish Docker Image на SHA релиза через scripts/watch_ci.ps1 и digest GHCR.
- Временный сервер остановлен. Обновление вручную после проверки TLS, копии, восстановления и прав. Production не изменён.

## GeoAtlas — UI Consistency & Design System Polish (13.12.2026)

- **Текущая задача:** Централизованная унификация дизайн-системы, кнопок, состояний взаимодействия и картографических контролов без редизайна главной `3.2` и без изменения серверного кода/API/`APP_VERSION`.
- **Изменения:** расширена система кнопок и компонентов в `public/design-system.css` (Primary, Secondary, Outline, Ghost, Danger, Icon, Toggle, Disabled, Loading, размеры sm/md/lg, мобильные `44px`, поля ввода, вкладки, модалки, тосты, мост для модульных кнопок), унифицированы контролы Leaflet/MapLibre в `public/map-controls.css` и `public/map-workspace.css`, подключён `design-system.css` в `help.html`, `laboratory.html`, `maps3d.html`, `methodology.html`, `user_map.html`, обновлён кэш `sw.js` (`geoatlas-public-v27`).
- **Проверки:** сопоставимые скриншоты До/После на 6 репрезентативных страницах (`1920x1080` light/dark + `390x844`, `0` ошибок JS, `0` горизонтального переполнения), smoke 9 остальных страниц (`has_ds: true`, `HTTP 200`, `0` ошибок), `tests/test_landing_browser.py` (`8 passed`), `node --check sw.js` и `git diff --check` — OK.

## GeoAtlas 3.7.0 — Diploma & Research Documentation (13.12.2026)

- **Текущая задача:** Подготовлен полный структурированный комплект материалов ВКР в `docs/diploma/` (16 файлов + `docs/release/geoatlas-3.7.0.md`) без изменения кода приложения, `APP_VERSION` и production.
- **База:** `main` @ `be439564a485166207ed1d80cf59f29d04fbb312` (`GeoAtlas 3.6.0`, CI `49043699008`, Docker `49043699096`, образ `ghcr.io/kazuzjkee/geoatlas:sha-be43956`).
- **Выполнено:**
  - Контрольный замер `GZip=4` (`scripts/load_test.py --users 50,100,200 --duration 8`, 1 воркер `uvicorn`): `50 VU` (`44.88 RPS`, `P50 558.4 мс`, `P95 4353.0 мс`, `0% err`), `100 VU` (`61.99 RPS`, `P50 1474.4 мс`, `P95 3928.7 мс`, `0% err`), `200 VU` (`57.84 RPS`, `P50 2629.4 мс`, `P95 5742.2 мс`, `0% err`), пик RAM `302–329 МБ`.
  - Подготовлены все P0/P1/P2 документы ВКР (`docs/diploma/README.md`, паспорт, архитектура с 7 Mermaid-диаграммами, модель БД `v1–v9` с 6 ER-диаграммами, алгоритмы, источники данных, исследования и протокол апробации, результаты испытаний, научный аппарат, требования, аналоги, ограничения, структура ВКР, демонстрации 3/7/12 мин, 24 вопроса комиссии, реестр иллюстраций).
  - Обновлены `docs/performance-benchmark.md`, `docs/release/geoatlas-3.7.0.md`, `docs/task-progress.md`, `README.md`.
- **Следующее необходимое действие:** проверка внутренних ссылок и `git diff --cached --check`, commit (`docs: prepare GeoAtlas diploma and research documentation`), `git push origin main` и проверка срабатывания CI. Production не обновлять.

## GeoAtlas 3.6.0 — Production Stability & Reliability (Этап 9, 13.12.2026)

- **Текущая задача:** Завершены код, нагрузочное сравнение До/После, Docker/DR, Playwright- и `/browser`-приёмка, полный `pytest` и release-документация `3.6.0`; выполняется финальный commit/push на `main` и ожидание `scripts/watch_ci.ps1`.
- **База:** `main` @ `b290d20e621b3c70d3005748451db3edb630775d` (`GeoAtlas 3.5.0`), Python `3.11.18`, Docker `29.9.3`.
- **Итоги проверок финального состояния:**
  - Полный `pytest -v --tb=short` (Python `3.11.18`, изолированный `%TEMP%`): **`305 passed, 132 skipped, 2 warnings` за `124.20 с`** (`0 failed`; `128` opt-in Playwright + `4` офлайн ETL DEM).
  - Playwright E2E (6 ключевых сьютов, Chromium на `127.0.0.1:8176`): **`24 passed` за `219.18 с`** (`test_landing_browser`, `test_admin_316_browser`, `test_help_browser`, `test_statistics_browser`, `test_map_manager_browser`, `test_ux_32_browser`).
  - Живая визуальная приёмка (`/browser`): подтверждены `/` (`3.2` слайд-шоу, темы, `390x844`, футер), `/register`, `/login`, `/map/rostov`, `/analytics`, `/studio`, `/laboratory`, `/help`, `/admin` (`app_version=3.6.0`, диагностика паспортов `55/55` и `44/44` с предупреждением `preschool_places` 2025 г., `0` JS-ошибок).
  - Статика и данные: `node --check public/remote-sensing.js` и `sw.js`, проверка 6 inline-скриптов `admin.html`, изолированный `import server`, SQLite `integrity_check=ok`, `foreign_key_check=[]`, `schema_migrations=[1..9]`, `scripts/check_geodata_quality.py` (`8 pass, 1 warn, 0 fail`), `docker compose config -q` — успешно.
  - Docker & DR (`geoatlas:stage5b-360`): пересборка при смене метаданных `75.35 с → 2.64 с`, холодный старт `1.86 с → 1.16 с`, `docker_smoke.py --require-terrain --require-sentinel` **PASSED**, 16-шаговая репетиция DR — **100% паритет SHA-256**.
- **Следующее необходимое действие:** `git status` / `git diff --cached --check`, commit (`feat: harden GeoAtlas production stability and reliability`), `git push origin main` и контроль `scripts/watch_ci.ps1` (`CI` и `Build and Publish Docker Image`). Production автоматически не обновлять.

## GeoAtlas 3.5.0 — академическая проверка и помощь, 12.12.2026

- База main `1df2113`. Реализованы /help, каталог по ролям, навигация, поиск, тур, контекстные ссылки и 8 дополнительных шаблонов Education. Первые 10 тестов Education и методологии прошли.
- Проверен архив mun_demography v20261126, опубликованный 27.11.2026 по CC BY 4.0. Извлечены 2022–2023 годы, 55 и 44 ОКТМО. Файлы в docs/imports/mun-demography. Временный архив вне проекта. Для локальных спутниковых расчётов задавать GEOATLAS_SENTINEL_DIR на geodata/sentinel.
- Пройдены два сценария tests/test_help_browser.py на изолированном стенде, 21 переход и проверка графиков реальных коэффициентов обоих регионов. Стенд остановлен. Снимки в docs/screenshots/help-3.5.0 и help_images.
- Подготовлены [релиз](../release/geoatlas-3.5.0.md), материалы ВКР и апробации, выполнены контрольные расчёты python -m scripts.academic_examples. Python 3.11.18 — 285 passed, 132 skipped, 2 warnings. JS, import server и Compose прошли. Геоданные — 8 pass, 1 warn, 0 fail.
- После отправки сверить git rev-parse HEAD с origin/main и выполнить scripts/watch_ci.ps1 для SHA этого коммита. Автоматический деплой не выполнять. Не обращаться к Portainer.

## GeoAtlas 3.4.0 — управление статистикой, 12.12.2026

- База — `main` на `2b923b4`. Откат 3.3.x завершён, проверки CI и Docker с публикацией прошли. Главная соответствует `2e3533a`.
- Подключены миграция 8, мастер, хранение версий, статистика в инструментах и проверка замены контейнера. Сценарии импорта, исправления, публикации, чтения студентом и обновления пройдены в изолированной среде. [Снимки и методика проверки](../release/geoatlas-3.4.0.md).
- Python 3.11.18, итоговый pytest 276 passed / 130 skipped, отдельно два теста Playwright. Node, изолированный импорт, Compose и контроль геоданных прошли с известным предупреждением о пропуске за 2025 год.
- Базовая реализация опубликована в `edd5945`. CI, Docker smoke с заменой контейнера и GHCR для неё подтверждены.
- Уточнение приёмки 3.4.0. Добавлены общий поиск, фильтры, каталог показателей и реестр источников, проверка номера публикации в активных вкладках, браузерный возврат из архива, [регламент обновления после восстановления TLS](../operations.md). Итог Python 3.11.18 — 277 passed / 130 skipped, отдельно два сценария Playwright. Для следующего SHA запускать scripts/watch_ci.ps1. Production не обновлять автоматически.


## GeoAtlas 3.2.0 — возврат после отказа от 3.3.x, 12.12.2026

- Владелец окончательно отказался от Cinematic Visual Experience и Animated Geographic Experience. База восстановления — `2e3533a` (`docs: complete GeoAtlas 3.2 acceptance evidence`), образ `sha-2e3533a`. Исторические коммиты `6c44225` и `536e9e5` остаются в Git; создаётся новый коммит возврата без переписывания истории.
- Отслеживаемые файлы приложения и тесты восстановлены из `2e3533a`; ресурсы, добавленные только для 3.3.x, исключены. Незакоммиченный локальный прототип 3.3.2 удалён. Посторонние untracked `.vscode/` и старый файл вывода оставлены нетронутыми.
- Проверка двух коммитов 3.3.x не выявила независимых функциональных или защитных исправлений. В новом образе исправляется ранее устаревшее значение `APP_VERSION` workflow на `3.2.0`; Service Worker получает новый ключ кэша `v22`, чтобы клиенты не использовали статические файлы 3.3.x.
- Проверка 12.12.2026: `index.html`, навигация, темы и общие стили побайтово совпадают с `2e3533a`. Изолированные браузерные проверки — **10 passed** (слайд-шоу, 320–2560 px, обе темы, подложки и автогидрография). Полный pytest Python 3.11.18 — **266 passed, 128 skipped, 2 warnings**. `node --check sw.js`, изолированный import, Compose и diff — успешно.
- Далее: просмотр staged diff, commit/push и `scripts/watch_ci.ps1`. Production не обновлять.

## GeoAtlas 3.2.0 — текущее состояние, 09.12.2026

- Ветка `main`, исходный HEAD `1c035165`; все полезные изменения 3.2 сохранены, `.vscode/` не включать в коммит. Не создавать ветки/worktree и не запускать Swarm.
- Изолированный браузерный стенд `127.0.0.1:8162`, временные каталоги `%TEMP%/geoatlas-ux32-final2/data` и `duel`; запускать только с `ENVIRONMENT=development` и `CSRF_TRUSTED_ORIGINS=http://127.0.0.1:8162`. Локальные настройки без явного override приводили к ложным CSRF 403. Содержимое `.env` не читалось.
- Браузерная приёмка: из 24 сценариев 22 прошли сразу; два старых Education-теста обновлены для подтверждения отправки и затем прошли. Дополнительно 2 теста подтвердили быстрый старт, fallback CARTO→Esri с атрибуцией и автогидрографию обеих пересобранных карт.
- Реестр статусов: все 6 P0 исправлены; 9 P1 исправлены и 3 частично. Исходные оценки AI-аудита не являются исследованием с реальными людьми; измерений удобства после правок нет.
- Версия 3.2.0 опубликована коммитом `9dae6fa`; Python 3.11.18: **266 passed, 128 skipped**, JS/inline syntax, geodata quality, import server и Compose/diff прошли. CI и Docker Build со smoke/GHCR — success (run 48203353706 и 48203353645). Файл релиза, UX-аудит и браузерные тесты, оставшиеся вне первого коммита, добавляются отдельным коммитом. Production не развёртывать.

## Архивный checkpoint начала 3.2

- **Текущая задача:** GeoAtlas 3.2 — Real User Experience & Exploratory Testing (завершены этапы 1–3: изолированное UX-исследование и оформление отчёта `docs/ux/user-journey-audit.md`; переход к планированию точечных исправлений Фазы 4).
- **Выполненные пункты:**
  - База для аудита: GeoAtlas 3.1.7 (`1c03516`), обе удалённые проверки CI/Docker зелёные; ветка `main`.
  - Поднят и затем корректно остановлен/очищен изолированный UX-стенд (`127.0.0.1:8160` + тестовая почта `127.0.0.1:8169` на временной БД без затрагивания рабочей БД или volume).
  - Проведено 7 независимых UI-only исследовательских прогонов (без чтения кода и без подсказок URL):
    1. Новый пользователь (`novice.ux`, оценка **6.0 / 10**)
    2. Студент-географ (`student.ux`, оценка **6.2 / 10**)
    3. Преподаватель географии (`teacher.ux`, оценка **5.0 / 10**)
    4. Исследователь-географ (`researcher.ux`, оценка **6.5 / 10**)
    5. Новый администратор (`admin.ux`, оценка **5.0 / 10**)
    6. Мобильный пользователь (`320×740`, `390×844`, `430×932`, оценка **5.0 / 10**)
    7. Стресс- и edge-case тестирование (оценка **6.5 / 10**)
  - Подготовлен консолидированный аудит [docs/ux/user-journey-audit.md](file:///c:/Users/nevex/Desktop/%D0%B4%D0%B8%D0%BF%D0%BB%D0%BE%D0%BC/docs/ux/user-journey-audit.md) с выделением подтверждённых P0 (6 шт.), P1 (12 шт.), P2 (7 шт.) и P3 проблем, проверкой скриншотов и разделением багов продукта от особенностей тестовой среды.
- **Ключевые подтверждённые P0/P1 проблемы для плана Фазы 4:**
  - P0: подмена данных студента (`Анна Новикова` / `null%`) на `rostov_quiz_map.html`; видимая студенту кнопка `Кабинет` → `/admin` (403 JSON) и неправильная маршрутизация/доступ преподавателя на `/admin`; `GET /api/student/dashboard` (403) + фиктивные метрики в профиле преподавателя и демо-модалке до входа; `HTTP 405` при загрузке связанных заданий в `/atlases`; сырой `HTTP 409` JSON на кнопке экспорта Moodle/1C; перекрытие боковых панелей без `✕` в мобильном `/laboratory`.
  - P1: сломанное состояние шапки после logout/потери сессии (нет «Войти», остаётся `🔔`); обрезка тулбара и меню `Экспорт ▾` в `/laboratory`; неработающие `Подписи МО` (`glyphs`) и обрезка A4-предпросмотра в `/studio`; сброс карты в zoom 0 в `/analytics`; отсутствие итогового экрана 10/10 и обрезка фильтров в `/practicum`; дубликаты проектов при double-click в `/laboratory` и `/studio` + отсутствие `beforeunload`; проблемы карты РО (`quiz` подсказка, автоскролл геосправки, поиск); баги `/education` (утечка баннера инвайта, выбор группы, уведомления); контраст графиков и таблица качества геоданных на `/admin`; мобильные горизонтальные переполнения.
- **Изменённые файлы (текущий этап):** `docs/ux/user-journey-audit.md`, `docs/development/checkpoint.md` (исходный код приложения ещё не менялся).
- **Следующее необходимое действие:** вернуться в режим планирования (`enter_plan_mode`), изучить конкретные затронутые файлы исходного кода и составить точечный план исправлений Фазы 4 и целевой верификации (Playwright + pytest на Python 3.11).
