# GeoAtlas 3.8.0 — Production Readiness Report

**Дата оценки:** 13.12.2026
**Релиз / версия приложения:** `GeoAtlas 3.8.0` (`schema_migrations v1–v10`, Service Worker `geoatlas-public-v29`)
**Рабочая ветка:** `main` (от базы `7925680f95f13a442a6861e90fc0e14720318162`)

## 1. Итоговый вердикт

- **Техническая готовность платформы:** **УСЛОВНО ГОТОВО К УЧЕБНОЙ ЭКСПЛУАТАЦИИ (CONDITIONAL GO)**.
- **Публичный массовый запуск реальных пользователей без ограничений:** **ЗАБЛОКИРОВАНО (NO-GO до снятия организационно-правовых и инфраструктурных блокеров)**.

Все технические направления релиза `3.8.0` (single-build CI/CD с проверкой `IMAGE_ID`, обязательный Playwright в CI, non-root контейнер `10001:10001` с fail-closed защитой томов `0:0` и утилитой миграции прав, единый валидируемый географический контекст и сквозные переходы между модулями, блок «Продолжить работу» в `/education`, доступность и deep-link Центра помощи, а также техническая обратная связь с миграцией БД №10 и разбором в `/admin`) подтверждены автоматизированными и браузерными проверками на изолированном стенде.

## 2. Матрица готовности (16 критериев)

| № | Область проверки | Статус | Фактическое основание / ограничение |
| --- | --- | --- | --- |
| 1 | Ядро API и юнит/интеграционные тесты (`pytest`) | **PASS** | Python `3.11.18`, изолированный `%TEMP%`: `326 passed, 132 skipped, 2 warnings`, `0 failed`. |
| 2 | Схема SQLite и миграции `v1–v10` | **PASS** | Идемпотентный `db.init_db()`, `schema_migrations=[1..10]`, `PRAGMA integrity_check=ok`, `foreign_key_check=[]`. |
| 3 | Единый географический контекст и сквозные переходы | **PASS** | `GeoAtlasWorkspace.context`, немолчаливые баннеры (`russia` и др.), `tests/test_integration_380.py` (`5 passed`), живая приёмка `/browser`. |
| 4 | Рабочее пространство `/education` и снимки заданий | **PASS** | Блок «Моё рабочее пространство · Продолжить работу» без новых таблиц; неизменяемость снимков подтверждена (`test_studio_browser.py`, `test_education_browser.py`). |
| 5 | Доступность (клавиатура, ARIA, контраст, `320–2560 px`) | **PASS** | `tests/test_ux_a11y_380.py`, `test_navigation_browser.py` (`14/14`), `test_map_workspace_browser.py` (`7/7`), [accessibility-validation.md](accessibility-validation.md). |
| 6 | Центр помощи и техническая обратная связь | **PASS** | Deep-links `/help?topic=`, лайтбокс, 7 категорий и 4 статуса `technical_feedback` без ПДн/cookies, разбор в `/admin` (`tab-legal-compliance`). |
| 7 | Расширенный Playwright-прогон (`tests/*_browser.py`) | **PASS** | `123 passed` across 25 files; `2 skipped` (отключённый HydroSHEDS); `0` UI-регрессий. |
| 8 | Живая браузерная приёмка (`browser` subagent) | **PASS** | Все 4 сквозных сценария на `127.0.0.1:8182`, `0` ошибок консоли JS, сохранён дизайн главной `3.2` и тёмная тема Folium. |
| 9 | Производительность (`GZip=9` vs `GZip=4`, 50–200 VU) | **PASS** | `GZip=4` снижает CPU на `8.7–23.0 п.п.` и ускоряет 50 VU P50/P95 на `9–13%`; рабочий профиль 1–2 группы на воркер. |
| 10 | Качество геоданных и лицензионные инварианты | **WARN** | `scripts/check_geodata_quality.py`: `8 pass, 1 warn, 0 fail` — сохранён реальный пропуск `preschool_places` за 2025 г. у 1 МО Ростовской области; `HydroSHEDS` и скрытые регионы отключены. |
| 11 | Безопасность (авторизация, CSRF, роли, XSS, rate-limit) | **PASS** | Обязательная авторизация сохранена, 149-ФЗ `content_reports` и 152-ФЗ `privacy_requests` сохранены, `test_security*` и `test_legal*` пройдены. |
| 12 | CI/CD (single-build Docker, docs fast-path, Playwright CI) | **PASS** | `tests/test_devops_380.py` (`10 passed`), YAML-валидация 5 workflow, `scripts/check_docs.py` (`0 issues`); удалённый прогон контролируется через `scripts/watch_ci.ps1`. |
| 13 | Non-Root Docker (`10001:10001`), `--read-only`, миграция тома `0:0` | **WARN** | Конфигурация `Dockerfile`, `docker-compose.yml`, `entrypoint_check.py`, `migrate_volume_permissions.py` и `docker_smoke.py` проверены тестами; локальный Docker Desktop daemon на Windows был остановлен — фактическая `linux/amd64` сборка и smoke-проверка выполняются в GitHub Actions `Build and Publish Docker Image`. |
| 14 | Резервное копирование и аварийное восстановление (DR) | **PASS** | SQLite Backup API, `scripts/backup_sqlite.py`, актуализированы [operations.md](operations.md) и [disaster-recovery.md](disaster-recovery.md) с инструкцией миграции прав `0:0 → 10001:10001`. |
| 15 | Юридическая готовность оператора ПДн (152-ФЗ, ЮФУ) | **FAIL** | Документы `/privacy`, `/terms`, `/consent` в статусе черновика (`public_launch_ready=false`); требуется утверждение оператором ЮФУ ([legal/university-approval.md](legal/university-approval.md)). |
| 16 | Инфраструктура удалённого деплоя (`*.r61.net` / Portainer) | **FAIL** | Сертификат `*.r61.net` истёк `12.12.2026`; удалённый автодеплой не выполняется, обновление production — только вручную администратором хоста по тегу `sha-<commit>`. |

## 3. Обязательные блокирующие условия перед открытием для широкой аудитории

1. **Согласование оператора ПДн (ЮФУ) и утверждение комплекта 152-ФЗ:** заполнение реквизитов оператора (`GEOATLAS_OPERATOR_*`), утверждение документов и перевод `GEOATLAS_LEGAL_STATUS=approved`.
2. **Обновление TLS-сертификата `*.r61.net`** и ручная миграция прав legacy-тома `geoatlas_data` (`0:0 → 10001:10001`) через `scripts/migrate_volume_permissions.py` перед переходом production на образ `3.8.0`.
3. **Лицензионные ограничения:** `GEOATLAS_HYDROLOGY_ENABLED=0` (HydroSHEDS v1) и скрытые регионы (`russia`, `adygey`, `volgograd`, `astrakhan`, `stavropol`) остаются отключёнными.

Связанные отчёты: [release/geoatlas-3.8.0.md](release/geoatlas-3.8.0.md), [ci-cd.md](ci-cd.md), [geographic-context.md](geographic-context.md), [accessibility-validation.md](accessibility-validation.md), [performance-benchmark.md](performance-benchmark.md), [security-validation.md](security-validation.md), [disaster-recovery.md](disaster-recovery.md), [operations.md](operations.md).
