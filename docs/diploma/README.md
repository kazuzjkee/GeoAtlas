# Комплект материалов ВКР — GeoAtlas (3.7.0)

Единый навигационный индекс технических, научных, методических и демонстрационных материалов платформы **GeoAtlas** (базовая версия кода `3.6.0`, коммит `be439564a485166207ed1d80cf59f29d04fbb312`, документационный этап `3.7.0`).

> Все числовые показатели, схемы и формулы основаны на фактическом коде репозитория, результатах тестов и отчётах предыдущих релизов. Формулировки научного аппарата и план ВКР являются рабочими проектами и подлежат согласованию с научным руководителем.

## 1. Структура каталога `docs/diploma/`

| Приоритет | Документ | Назначение в ВКР |
| --- | --- | --- |
| P0 | [project-passport.md](project-passport.md) | Паспорт программного продукта GeoAtlas |
| P0 | [architecture.md](architecture.md) | Фактическая архитектура и 7 Mermaid-диаграмм (система, компоненты, развёртывание, use-case, последовательности) |
| P0 | [database-model.md](database-model.md) | Модель БД SQLite WAL (миграции `v1–v9`), 6 предметных ER-диаграмм, индексы и транзакции |
| P0 | [algorithms.md](algorithms.md) | Математические и географические алгоритмы, формулы, библиотеки, погрешности |
| P0 | [data-sources.md](data-sources.md) | Реестр источников геоданных, лицензий, ограничений и атрибуции |
| P0 | [research-results.md](research-results.md) | Три воспроизводимых научных исследования (`3.5.0`) и протокол будущей академической апробации |
| P0 | [testing-results.md](testing-results.md) | Результаты функциональных, браузерных, нагрузочных (`3.6.0` + контроль `GZip=4`), защитных, DR и геоданных проверок |
| P1 | [research-framework.md](research-framework.md) | Рабочий научный аппарат ВКР (актуальность, объект, предмет, цель, задачи, методы, положения к защите) |
| P1 | [functional-requirements.md](functional-requirements.md) | Функциональные и нефункциональные требования по ролям с трассировкой на модули и тесты |
| P1 | [analogues.md](analogues.md) | Объективное сравнение GeoAtlas с QGIS, ArcGIS Online, Google Earth Engine, OSM и учебными атласами |
| P1 | [limitations.md](limitations.md) | Технические, картографические, правовые и испытательные ограничения платформы |
| P1 | [thesis-outline.md](thesis-outline.md) | Предлагаемый план ВКР (главы 1–3) с привязкой к подготовленным материалам и рисункам |
| P1 | [demonstration.md](demonstration.md) | Сценарии защиты на 3, 7 и 12 минут + резервный локальный сценарий при недоступности production |
| P1 | [defense-questions.md](defense-questions.md) | 24 вопроса комиссии с обоснованными ответами на основе реальной реализации |
| P2 | [figures/README.md](figures/README.md) | Реестр существующих иллюстраций и скриншотов с рекомендуемыми подписями для ВКР |

## 2. Связанные документы проекта (переиспользуемые первоисточники)

- **Эксплуатация и готовность:** [production-readiness.md](../production-readiness.md), [performance-benchmark.md](../performance-benchmark.md), [security-validation.md](../security-validation.md), [disaster-recovery.md](../disaster-recovery.md), [operations.md](../operations.md).
- **Наука и методика:** [research-examples.md](../research-examples.md), [academic-validation.md](../academic-validation.md), [diploma-materials.md](../diploma-materials.md), [user-guide.md](../user-guide.md).
- **Модули платформы:** [education.md](../education.md), [atlases.md](../atlases.md), [timeline.md](../timeline.md), [studio.md](../studio.md), [terrain.md](../terrain.md), [remote-sensing.md](../remote-sensing.md), [hydrology.md](../hydrology.md), [map-manager.md](../map-manager.md), [data-management.md](../data-management.md).
- **Правовое соответствие РФ:** [legal/compliance-matrix.md](../legal/compliance-matrix.md), [legal/university-approval.md](../legal/university-approval.md), [legal/geodata-licenses.md](../legal/geodata-licenses.md), [legal/release-checklist.md](../legal/release-checklist.md).
- **Релизы:** [geoatlas-3.6.0.md](../release/geoatlas-3.6.0.md), [geoatlas-3.5.0.md](../release/geoatlas-3.5.0.md), [geoatlas-3.7.0.md](../release/geoatlas-3.7.0.md).
