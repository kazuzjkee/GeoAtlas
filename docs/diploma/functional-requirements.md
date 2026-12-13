# Функциональные и нефункциональные требования GeoAtlas

Требования систематизированы по фактической реализации `GeoAtlas 3.6.0` с привязкой к модулям и подтверждающим проверкам.

## 1. Функциональные требования по ролям

### Студент (`role = student`)
| ID | Требование | Реализующий модуль | Подтверждение |
| --- | --- | --- | --- |
| FR-S1 | Просмотр региональных карт (`55` МО РО, `44` МО КК) с автоматическим отображением рек и водоёмов, поиск объектов и открытие географических паспортов | `server.py`, `main.py`, `public/map-workspace.js` | `tests/test_ux_32_browser.py`, `tests/test_analytics.py` |
| FR-S2 | Анализ муниципальной статистики, земного покрова ESA WorldCover, 3D-рельефа, профилей высот, Time Atlas, Map Studio, Лаборатории и Sentinel-2 | `routers/laboratory.py`, `timeline.py`, `studio.py`, `remote_sensing.py`, `terrain.py` | `tests/test_laboratory.py`, `test_timeline.py`, `test_studio_api.py`, `test_terrain.py`, `test_remote_sensing.py` |
| FR-S3 | Прохождение практикума, словаря, карточек и дуэлей 1v1 (WebSocket + HTTP fallback) | `server.py`, `quiz.js`, `public/practicum.js` | `tests/test_education.py`, `tests/test_duel.py`, `tests/test_reliability_audit.py` |
| FR-S4 | Вступление в учебные группы по инвайту, выполнение заданий, сохранение черновиков и отправка неизменяемого снимка работы | `routers/education.py`, `education_store.py` | `tests/test_education_232.py`, `tests/test_ux_32_browser.py` |
| FR-S5 | Чтение назначенных учебных атласов, учёт прогресса по главам, доступ к справочному центру (`/help`) и кабинету конфиденциальности (`/account/privacy`) | `routers/atlases.py`, `routers/help.py`, `routers/legal.py` | `tests/test_atlases.py`, `tests/test_help_browser.py`, `tests/test_legal_compliance.py` |

### Преподаватель (`role = teacher / dean`)
| ID | Требование | Реализующий модуль | Подтверждение |
| --- | --- | --- | --- |
| FR-T1 | Создание учебных групп, генерация приглашений и управление составом | `routers/education.py`, `education_store.py` | `tests/test_education_232.py` |
| FR-T2 | Создание версионированных заданий из `27` редактируемых шаблонов, выбор инструмента и срока | `education_templates.py`, `routers/education.py` | `tests/test_education_232.py` |
| FR-T3 | Ручная проверка отправленных работ, публикация замечаний, выставление оценок и экспорт журнала | `routers/education.py`, `education_store.py` | `tests/test_education_232.py`, `tests/test_ux_32_browser.py` |
| FR-T4 | Создание, версионирование, публикация и назначение учебных атласов с экспортом в PDF | `routers/atlases.py`, `atlas_store.py` | `tests/test_atlases.py` |

### Исследователь (студент/преподаватель в аналитическом сценарии)
| ID | Требование | Реализующий модуль | Подтверждение |
| --- | --- | --- | --- |
| FR-R1 | Построение буферов (AEQD), пересечений (Альберс), зональной статистики DEM/WorldCover и межрегионального сравнения 2–5 МО | `lab_engine.py`, `routers/laboratory.py` | `tests/test_academic.py`, `tests/test_laboratory.py` |
| FR-R2 | Построение тематических карт по встроенным рядам и пользовательскому CSV по точному ОКТМО (классификация Дженкса, квантили, равные интервалы) | `studio_core.py`, `routers/studio.py` | `tests/test_studio_api.py`, `tests/test_academic.py` |
| FR-R3 | Расчёт спектральных индексов Sentinel-2 (NDVI, NDWI, MNDWI, NDBI, NDMI) и разности дат на общей маске SCL | `sentinel_runtime.py`, `routers/remote_sensing.py` | `tests/test_remote_sensing.py`, `tests/test_academic.py` |

### Администратор (`role = admin / dean`)
| ID | Требование | Реализующий модуль | Подтверждение |
| --- | --- | --- | --- |
| FR-A1 | Map Manager: 5-шаговый импорт ZIP/GeoJSON, валидация CRS/атрибутов, атомарная публикация и хранение в `GEOATLAS_DATA_DIR` | `map_manager.py`, `server.py`, `public/map-manager-admin.js` | `tests/test_ux_map_upload.py`, `tests/test_map_manager_browser.py` |
| FR-A2 | Data Manager: импорт CSV/XLSX, сопоставление ОКТМО, версионирование, публикация и откат статистических наборов | `statistics_table.py`, `geo_statistics.py`, `routers/statistics.py` | `tests/test_statistics.py`, `tests/test_statistics_browser.py` |
| FR-A3 | Мониторинг SQLite, диагностика качества геоданных, аудит, горячее резервирование и обработка обращений по 152-ФЗ / жалоб | `server.py`, `geodata_monitor.py`, `backup_service.py`, `legal_store.py` | `tests/test_admin.py`, `tests/test_admin_316_browser.py`, `tests/test_operations.py` |

## 2. Нефункциональные требования

| Категория | Требование | Фактическая реализация и проверка |
| --- | --- | --- |
| **Безопасность** | Обязательная авторизация функциональных разделов; защита от XSS, CSRF, CSWSH, SQLi, CSV/XML-инъекций и ZIP/XLSX-бомб; изоляция проектов и ПДн | `auth_service.py` (scrypt), `_safe_inline_json`, CSRF Origin, WS `Origin` (`4403`), потоковый лимит распаковки, `Cache-Control: no-store`; `tests/test_security_audit.py`, `tests/test_stage1_security.py` |
| **Производительность** | Обслуживание конкурентной работы учебных групп без блокировок SQLite и ошибок `5xx` | SQLite WAL, lock-free `_read_conn()`, миграция `v9` (3 индекса), кэши HTML/JSON/статистики, `GZipMiddleware(compresslevel=4)`; [performance-benchmark.md](../performance-benchmark.md) |
| **Сохранность данных** | Транзакционные миграции `v1–v9`, горячее резервное копирование без остановки сервера и проверяемое восстановление | `db.py` (`_exec_sql_statements` + `BEGIN IMMEDIATE`), `scripts/backup_sqlite.py` (SQLite Backup API + SHA-256 + `-maps.tar.gz`); [disaster-recovery.md](../disaster-recovery.md) |
| **Интерфейс и доступность** | Единая дизайн-система, светлая и тёмная темы, адаптивность `320–2560 px`, сохранение слайд-шоу `3.2`, видимая атрибуция | `public/design-system.css`, `public/a11y.js`, `tests/test_landing_browser.py`, `tests/test_ux_32_browser.py` |
| **Научная корректность** | Пропуск хранится как `null`/`NoData`, `nearest-neighbor` для категориальных растров, различение DSM и DTM, проверяемые формулы | `tests/test_academic.py`, `scripts/check_geodata_quality.py`, `methodology.html` |
| **Образовательные сценарии** | Неизменяемые снимки сдач, отсутствие автоматической аттестации без проверки преподавателем, открытая справка и шаблоны | `education_store.py`, `help_center.py` (`21` руководство), `education_templates.py` (`27` шаблонов) |
