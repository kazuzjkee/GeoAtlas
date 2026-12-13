# Предлагаемая структура выпускной квалификационной работы (GeoAtlas)

> **Статус:** предварительный рабочий план ВКР для согласования с научным руководителем. Содержит привязку каждого подраздела к уже подготовленным документам, диаграммам и таблицам репозитория.

## Введение
- Актуальность, проблема, объект, предмет, цель, задачи, методы, практическая значимость и положения к защите → [research-framework.md](research-framework.md), [project-passport.md](project-passport.md).

## Глава 1. Теоретические основы образовательных геоинформационных систем
1. **Геоинформационные системы и веб-картография в высшем образовании:** роль открытых пространственных стандартов (`WGS84`, `Albers`, `MVT`, `Terrarium`, `GeoJSON`) → [algorithms.md](algorithms.md), [architecture.md](architecture.md).
2. **Электронные и учебные атласы:** от статических карт к интерактивным версионированным учебным атласам (`/atlases`) → [../atlases.md](../atlases.md).
3. **Пространственные и статистические данные в географическом образовании:** требования к сопоставимости ОКТМО, атрибуции, лицензиям и обработке пропусков (`NoData`) → [data-sources.md](data-sources.md).
4. **Сравнительный анализ существующих решений:** QGIS, ArcGIS Online, Google Earth Engine, OSM и учебные веб-атласы (сводная таблица) → [analogues.md](analogues.md).
5. **Постановка задачи разработки:** целевые роли, функциональные и нефункциональные требования → [functional-requirements.md](functional-requirements.md).

## Глава 2. Проектирование и разработка платформы GeoAtlas
1. **Функциональные и нефункциональные требования по ролям** (студент, преподаватель, исследователь, администратор) → [functional-requirements.md](functional-requirements.md).
2. **Архитектура программного комплекса:** FastAPI, SQLite WAL, Leaflet, MapLibre GL JS, Chart.js, Docker, GHCR, GitHub Actions, Portainer (диаграммы 1–7) → [architecture.md](architecture.md).
3. **Модель базы данных и миграции `v1–v9`:** 6 предметных ER-диаграмм, транзакции `BEGIN IMMEDIATE`, lock-free чтение `_read_conn()`, индексы и версионирование → [database-model.md](database-model.md).
4. **Источники и конвейер подготовки геоданных:** OSM, БДМО Росстата / «Если быть точным», Copernicus DEM GLO-30, ESA WorldCover, Sentinel-2 L2A, манифесты `SHA-256`, лицензионные ограничения (HydroSHEDS, GADM) → [data-sources.md](data-sources.md), [../release/geodata.md](../release/geodata.md).
5. **Математические и географические алгоритмы:** равновеликие площади, буферы AEQD, геодезия WGS84, зональная статистика, уклон Хорна и TRI (DSM vs DTM), 5 индексов Sentinel-2, классификация Дженкса → [algorithms.md](algorithms.md).
6. **Реализация функциональных модулей:** карты и паспорта, 3D-рельеф, Лаборатория, Time Atlas, Map Studio, ДЗЗ, Education, Учебные атласы, Map Manager, Data Manager, Справочный центр → [project-passport.md](project-passport.md), [figures/README.md](figures/README.md).
7. **Авторизация, информационная безопасность и соответствие 152-ФЗ:** scrypt, CSRF, CSP, CORS, WS Origin, потоковые лимиты ZIP/XLSX, согласия и кабинет конфиденциальности → [../security-validation.md](../security-validation.md), [../legal/compliance-matrix.md](../legal/compliance-matrix.md).

## Глава 3. Практическое применение, испытания и оценка GeoAtlas
1. **Образовательные сценарии работы студентов и преподавателей:** `27` шаблонов заданий, `21` руководство `/help`, 8 практических работ → [../user-guide.md](../user-guide.md), [../diploma-materials.md](../diploma-materials.md).
2. **Воспроизводимые научные исследования на базе платформы:** Азовский район (`2022–2024`), морфометрия у Геленджика, сезонный NDVI Sentinel-2 (таблицы и графики) → [research-results.md](research-results.md).
3. **Функциональное, браузерное и защитное тестирование:** `305 passed`, разбор `132 skipped` и `2 warnings`, `24` Playwright E2E-теста, живая приёмка → [testing-results.md](testing-results.md).
4. **Производительность и конкурентный доступ:** замеры `10–200 VU` До/После (`3.6.0`), контрольный замер `GZip=4` (`3.7.0`), 20-поточный стресс SQLite WAL → [testing-results.md](testing-results.md), [../performance-benchmark.md](../performance-benchmark.md).
5. **Надёжность, Docker и аварийное восстановление:** сборка образа, `docker_smoke.py`, 16-шаговая репетиция DR (`100%` паритет SHA-256), регламент Portainer → [../disaster-recovery.md](../disaster-recovery.md), [../production-readiness.md](../production-readiness.md).
6. **Программа будущей академической апробации и известные ограничения:** протокол с реальными участниками, технические, научные и правовые ограничения → [research-results.md](research-results.md), [limitations.md](limitations.md).

## Заключение
- Сводка выполненных задач, практический результат, честный статус готовности (`Conditional GO` до утверждения документов 152-ФЗ ЮФУ и продления TLS `*.r61.net`) и перспективы развития.

## Список источников и Приложения
- Приложение А: Паспорт программного продукта ([project-passport.md](project-passport.md)).
- Приложение Б: Архитектурные и ER-диаграммы ([architecture.md](architecture.md), [database-model.md](database-model.md)).
- Приложение В: Иллюстрации интерфейсов ([figures/README.md](figures/README.md)).
- Приложение Г: Бланк и анкета будущей академической апробации ([../academic-validation.md](../academic-validation.md)).
