# GeoAtlas 3.8.0 — Final Integration & Engineering Quality

**Дата релиза:** 13.12.2026
**Базовый коммит:** `7925680f95f13a442a6861e90fc0e14720318162` (`GeoAtlas 3.6.0` + документация `3.7.0` + UI Polish + Folium Dark Theme Hotfix)
**Схема БД:** SQLite WAL, `schema_migrations v1–v10` (добавлена миграция №10 `3.8.0_technical_feedback`)
**Service Worker:** `geoatlas-public-v29`

## 1. Ключевые изменения

### P0 — Инженерная инфраструктура, CI/CD и Non-Root Docker
- **Единая сборка Docker в CI/CD (`.github/workflows/ci.yml`, `.github/workflows/docker-publish.yml`, [ci-cd.md](../ci-cd.md)):** устранена тройная пересборка образа на один коммит. В `docker-publish.yml` образ собирается один раз (`load: true`, `push: false`, кэш GHA и `actions/cache@v5` для `geodata/sentinel`), проверяется скриптом `scripts/docker_smoke.py --require-terrain --require-sentinel` по точному `IMAGE_ID`, после чего именно проверенный образ тегируется (`sha-<short>`, а `:main` — только при совпадении с актуальным `refs/heads/main`) и публикуется в GHCR с минимальными правами (`contents: read`, `packages: write`) и `concurrency`.
- **Быстрый путь для документации (`scripts/check_docs.py`):** добавлен внутренний job `classify` и валидатор `scripts/check_docs.py` (UTF-8, внутренние ссылки, секреты, fenced-блоки) с исключением runtime/тестовых ресурсов (`docs/imports/**`, `help_center.py`, `public/**`). Оба workflow запускаются без `paths-ignore`. Для документации выполняется проверка ссылок, а итоговые jobs учитывают предусмотренные пропуски.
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
- **Техническая обратная связь («Сообщить о проблеме»):** миграция №10 `technical_feedback` (`db.py`), API `/api/feedback/meta`, `POST /api/feedback`, `GET /api/feedback/my`, `GET/PATCH /api/admin/technical-feedback` (`legal_store.py`, `routers/legal.py`), 7 категорий, 4 статуса (`new`, `in_review`, `resolved`, `closed`) с историей обработки `history_json`, редактируемые безопасные метаданные (`module`, `app_version`, `region`, `category`) с привязкой к user_id, заголовком, описанием, отметками времени, статусом и служебным комментарием. Для отправки нужен вход, доступ к своей истории даёт /api/feedback/my, к разбору — административная роль. Лимит на процесс составляет 3 обращения за 60 с для пары IP и user_id. Содержимое cookie и токены не прикладываются автоматически, модалка из меню/футера/справки и таблица разбора в `/admin` (`tab-legal-compliance`) с сохранением 149-ФЗ `content_reports`.

## 2. Сопоставимый нагрузочный тест `GZip=9` vs `GZip=4`

Замеры выполнены на изолированном одноворкерном `uvicorn` (`SQLite WAL`, `scripts/load_test.py --users 50,100,200 --duration 8.0`, переменная `GEOATLAS_GZIP_LEVEL`):

| Режим | 50 VU (RPS / P50 / P95 / CPU / RAM) | 100 VU (RPS / P50 / P95 / CPU / RAM) | 200 VU (RPS / P50 / P95 / CPU / RAM) |
| --- | --- | --- | --- |
| **`GZip=9`** | `43.55` / `607.12 мс` / `4953.54 мс` / `159.7%` / `974.5 МБ` (`0 err`) | `53.40` / `1660.36 мс` / `4523.74 мс` / `129.8%` / `318.9 МБ` (`0 err`) | `52.11` / `2912.91 мс` / `5924.28 мс` / `139.0%` / `459.6 МБ` (`0 err`) |
| **`GZip=4`** | `43.79` / `552.37 мс` / `4317.43 мс` / `145.5%` / `385.5 МБ` (`0 err`) | `53.35` / `1608.53 мс` / `4525.20 мс` / `121.1%` / `298.9 МБ` (`0 err`) | `50.47` / `3039.19 мс` / `5925.76 мс` / `116.0%` / `320.0 МБ` (`1 err`) |

В двух сохранённых файлах bench_gzip9.json и bench_gzip4.json записано **семь разных маршрутов** на ступень. В scripts/load_test.py предусмотрены те же семь адресов с разной частотой. Покрытие 29 маршрутов не подтверждено. При 50 VU P95 снизился на 12,8 %, при 100 и 200 VU почти не изменился. На 200 VU у GZip 4 меньше RPS и одна ошибка. Статус WARN. Это локальный опыт, оценка предельной ёмкости production не проводилась.

## 3. Приёмка и исправления после f6202cf

**FAIL в исходной сборке.** [Журнал Playwright](https://github.com/kazuzjkee/GeoAtlas/actions/runs/49135942647/job/151149711802) показывает ошибку импорта TestClient в tests/conftest.py до запуска браузера. В браузерном окружении не было ни httpx2, ни совместимого httpx. [Docker workflow](https://github.com/kazuzjkee/GeoAtlas/actions/runs/49135942644) тогда опубликовал sha-f6202cf независимо от падения CI. Не использовать этот тег.

- В оба браузерных задания добавлены тестовые зависимости из CI. В обязательном задании проверяется JUnit XML на наличие всех четырёх наборов и отсутствие пропусков. В расширенном исправлена подготовка паспорта и каталога RC. До публикации проверяются конкретный SHA, результат CI и отдельные обязательные jobs. [Схема выпуска](../ci-cd.md).
- Исправлена потеря года в исторической аналитике. Используется шкала выбранного показателя. Выбор года обновляет ссылки, отсутствующий год сопровождается пояснением. Проверены 2022 и 2023 для 03601000, population_avg и переход через Time Atlas в Map Studio, а также поведение для 1901.
- В спутниковом браузерном сценарии сначала раскрывается группа слоёв. Проверены запрос NDVI при включении и численный расчёт по полигону. Оба сценария офлайн-доступа к админке прошли с отдельной синтетической учётной записью.
- Для лаборатории проверены регион, муниципалитет и вид слоя, выходы в 3D и ДЗЗ, включая Краснодарский край. Слой stats лаборатории отображает собственный срез населения. Произвольный ряд и год из ссылки аналитики там не воспроизводятся. Спутниковые даты и масштаб DEM определяются соответствующими продуктами.

### Два сбоя обязательного Playwright на bd4608f

[Linux runner](https://github.com/kazuzjkee/GeoAtlas/actions/runs/49138820381/job/151158873134) выполнил 25 тестов, 23 прошли. [Сборка и smoke](https://github.com/kazuzjkee/GeoAtlas/actions/runs/49138820629) прошли, проверка CI остановила публикацию. У обоих стендов Python 3.11.18 и pytest 9.2.0. В CI были Playwright 1.66.0 и Chromium 160, локально 1.65.2 и 159. Оба сбоя воспроизведены локально без смены браузера.

- `test_help_navigation_search_tour` падал при 320 px. Два несжимаемых блока шапки вместе с отступами не помещались при широких системных шрифтах. До исправления с Arial ширина документа составляла 327 px, с Verdana 332 px. После уменьшения отступов шапки на экранах до 360 px получено 320 px во всех семи проверенных вариантах. Размер кнопок сохранён. Тест дополнительно проверяет правую границу меню при увеличенном межбуквенном интервале.
- `test_help_guide_destinations` находил скрытую ссылку `/help#topo`. Чистый checkout не содержал архивов рельефа. На контрольном стенде без DEM запрос метаданных вернул 503, карта перешла к статистике и скрыла панель. Теперь Playwright использует кэш Docker и проверяет MBTiles по обоим манифестам до запуска сервера. При отсутствии кэша используются те же проверяемые ресурсы релиза.
- С установленным DEM сохранённый слой предыдущего просмотра мог перекрывать `view=topo`. Исправлен приоритет явной ссылки и сохранение слоя в URL. Проверка дожидается сведений о высотах, проверяет активную кнопку, повторное открытие после перезагрузки и видимость ссылки. В JUnit обязательны четыре набора, минимум 25 сценариев и отсутствие пропусков.

## 4. Фактические результаты

| Контроль | Статус | Свидетельство |
|---|---|---|
| Локальная приёмка | PASS | Python 3.11.18 — 326 passed, 133 skipped, 2 warnings за 125,91 с. Локальный Playwright по последним результатам каждого сценария — 128 passed, 0 failed, 1 skipped (HydroSHEDS), включая 25 обязательных и новый тест передачи года. Проверены 15 JS, YAML, Compose, import server и 21 целевой тест. Качество данных — 8 pass, 1 warn, 0 fail. |
| Исходный pytest | PASS | task-20673, Python 3.11.18, 326 passed, 132 skipped, 2 warnings за 127,80 с |
| Обязательный Playwright | PASS | 25 из 25 локально на исходной приёмке. После исправления оба сценария справки, шапка 320 px, Sentinel на DEM и переходы рабочего пространства прошли локально. Ещё 6 тестов проверили CI и межмодульные переходы. |
| [CI 0f43c8e](https://github.com/kazuzjkee/GeoAtlas/actions/runs/49149444981) | PASS | Проверка документации, [серверные тесты](https://github.com/kazuzjkee/GeoAtlas/actions/runs/49149444981/job/151192812220), [обязательный Playwright](https://github.com/kazuzjkee/GeoAtlas/actions/runs/49149444981/job/151192812500) 25/25 без пропусков и ci-gate прошли. |
| Исходные 128 сценариев | WARN | В task-20585 было 100 passed, 7 failed, 19 errors, 2 skipped. После task-20608, 20638, 20643 осталось 123 passed, 3 failed, 2 skipped. После адресных проверок получено 127 passed, 0 failed, 0 errors, 1 skipped (HydroSHEDS) |
| С новой проверкой года | PASS | 128 прошли, 1 пропущен в 25 файлах. Сводка по последнему выполнению каждого node ID, обязательные 25 входят в итог. Это не единый запуск всех браузерных тестов |
| Интерактивная проверка | PASS | На локальном стенде проверены главная, 390×844, тёмная тема, восстановление проекта в Education, баннер отключённого региона, помощь по теме и обработка обращения. Участие реальных пользователей не заявляется |
| SQLite и права | PASS | Создана изолированная v9 кодом 7925680. Резервная копия восстановлена отдельно, два запуска v10, сохранена запись пользователя, integrity_check=ok, foreign_key_check пуст. Проверено повторное резервирование. На временном Docker volume проверены отказ 77, миграция владельца, UID/GID 10001, запись WAL/SHM и контроль копий |
| Локальная сборка | WARN | Docker Desktop не разрешил DNS registry-1.docker.io. Локальная проверка тома использовала кэшированный образ с актуальными скриптами. Обязательства по проверке финального образа выполняет Docker workflow |
| Данные | WARN | 8 pass, 1 warn, 0 fail. Сохранён пропуск preschool_places за 2025 год у одного МО Ростовской области |

[Готовность к эксплуатации](../production-readiness.md) · [Обновление и откат](../operations.md) · [Результаты GitHub Actions](https://github.com/kazuzjkee/GeoAtlas/actions). Сверяйте оба workflow для выбранного SHA и опубликованный digest. Обновление production выполняет оператор.
