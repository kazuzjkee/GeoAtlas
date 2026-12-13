# GeoAtlas 3.7.0 — Diploma & Research Documentation

**Дата завершения этапа:** 13.12.2026
**Базовая версия приложения и Docker-образа:** `GeoAtlas 3.6.0` (коммит `be439564a485166207ed1d80cf59f29d04fbb312`, образ `ghcr.io/kazuzjkee/geoatlas:sha-be43956`)
**Характер релиза:** документационный этап подготовки комплекта материалов ВКР (код приложения, `APP_VERSION`, база данных и production не изменялись).

## 1. Подготовленный комплект материалов ВКР (`docs/diploma/`)

Создан единый структурированный каталог [docs/diploma/README.md](../diploma/README.md), включающий 16 документов:
- **P0 (ядро):** паспорт продукта ([project-passport.md](../diploma/project-passport.md)), архитектура с 7 Mermaid-диаграммами ([architecture.md](../diploma/architecture.md)), модель БД SQLite WAL `v1–v9` с 6 предметными ER-диаграммами ([database-model.md](../diploma/database-model.md)), алгоритмы и формулы ([algorithms.md](../diploma/algorithms.md)), реестр источников данных и лицензий ([data-sources.md](../diploma/data-sources.md)), три воспроизводимых исследования и протокол апробации ([research-results.md](../diploma/research-results.md)), сводка технических испытаний ([testing-results.md](../diploma/testing-results.md)).
- **P1 (защита и методика):** рабочий научный аппарат ([research-framework.md](../diploma/research-framework.md)), требования по ролям ([functional-requirements.md](../diploma/functional-requirements.md)), сравнение с аналогами ([analogues.md](../diploma/analogues.md)), честные ограничения ([limitations.md](../diploma/limitations.md)), предварительный план ВКР ([thesis-outline.md](../diploma/thesis-outline.md)), сценарии демонстрации на 3/7/12 минут + локальный fallback ([demonstration.md](../diploma/demonstration.md)), 24 вопроса комиссии с ответами ([defense-questions.md](../diploma/defense-questions.md)).
- **P2 (иллюстрации):** реестр существующих скриншотов и диаграмм с подписями ([figures/README.md](../diploma/figures/README.md)).

## 2. Закрытие оставшихся технических уточнений (`3.6.0 → 3.7.0`)

- **Контрольный замер `GZipMiddleware(compresslevel=4)`:** выполнен на изолированном `uvicorn` (`127.0.0.1:8177`, `scripts/load_test.py --users 50,100,200 --duration 8`, тяжёлый 7-маршрутный пространственный профиль):
  - `50 VU`: `44.88 RPS`, `P50 558.40 мс`, `P95 4353.03 мс`, `P99 4988.68 мс`, `CPU 136.8%`, `RAM 329.2 МБ`, `0%` ошибок;
  - `100 VU`: `61.99 RPS`, `P50 1474.38 мс`, `P95 3928.70 мс`, `P99 5777.96 мс`, `CPU 121.6%`, `RAM 302.1 МБ`, `0%` ошибок;
  - `200 VU`: `57.84 RPS`, `P50 2629.42 мс`, `P95 5742.21 мс`, `P99 6569.53 мс`, `CPU 117.1%`, `RAM 317.3 МБ`, `0%` ошибок.
- **Уточнение результатов тестирования:** документально разведены `2` предупреждения (`StarletteDeprecationWarning` и `shapely.ops.transform`), `132 skipped` (`128` opt-in Playwright + `4` офлайн ETL DEM), отдельно пройденные `24` Playwright E2E-теста и оставшиеся непроверенными в `3.6.0` `104` узкопрофильных браузерных теста.

## 3. Проверки этапа 3.7.0

Изменялась исключительно документация: проверены все внутренние Markdown-ссылки, наличие секретов, соответствие диаграмм коду и `git diff --check` / `git diff --cached --check`. Полный `pytest` и пересборка Docker не запускались согласно правилам экономии ресурсов для docs-only этапа.
