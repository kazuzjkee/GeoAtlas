# GeoAtlas 3.8.0 — Production Readiness Report

**Дата оценки:** 13.12.2026
**Релиз / версия приложения:** `GeoAtlas 3.8.0` (`schema_migrations v1–v10`, Service Worker `geoatlas-public-v29`)
**Рабочая ветка:** `main` (от базы `7925680f95f13a442a6861e90fc0e14720318162`)

## 1. Итоговый вердикт

- **Техническая готовность платформы:** **УСЛОВНО ГОТОВО К УЧЕБНОЙ ЭКСПЛУАТАЦИИ (CONDITIONAL GO)**.
- **Публичный массовый запуск реальных пользователей без ограничений:** **ЗАБЛОКИРОВАНО (NO-GO до снятия организационно-правовых и инфраструктурных блокеров)**.

Решение относится к изолированной приёмке. Для конкретного SHA необходимы успешные удалённые проверки и подтверждение тега GHCR. Оператор отдельно проверяет целевую инфраструктуру.

## 2. Матрица готовности (16 критериев)

| № | Область проверки | Статус | Фактическое основание / ограничение |
| --- | --- | --- | --- |
| 1 | Ядро API и юнит/интеграционные тесты (`pytest`) | **PASS** | Финальный Python 3.11.18 — 326 passed, 133 skipped, 2 warnings. Отдельно пройден 21 целевой тест. |
| 2 | Схема SQLite и миграции `v1–v10` | **PASS** | Восстановлена копия схемы v9 из версии 7925680. Дважды применена v10, пользователь сохранён, integrity_check=ok, foreign_key_check пуст. В Docker проверены WAL/SHM и повторное резервирование. |
| 3 | Единый географический контекст и сквозные переходы | **WARN** | Проверены регион, ОКТМО, показатель и год для аналитики → Time Atlas → Studio. Лаборатория принимает географию и слой, но не воспроизводит произвольный исторический ряд. |
| 4 | Рабочее пространство `/education` и снимки заданий | **PASS** | Блок «Моё рабочее пространство · Продолжить работу» без новых таблиц; неизменяемость снимков подтверждена (`test_studio_browser.py`, `test_education_browser.py`). |
| 5 | Доступность (клавиатура, ARIA, контраст, `320–2560 px`) | **PASS** | `tests/test_ux_a11y_380.py`, `test_navigation_browser.py` (`14/14`), `test_map_workspace_browser.py` (`7/7`), [accessibility-validation.md](accessibility-validation.md). |
| 6 | Центр помощи и техническая обратная связь | **PASS** | Deep-links `/help?topic=`, лайтбокс, 7 категорий и 4 статуса `technical_feedback` без ПДн/cookies, разбор в `/admin` (`tab-legal-compliance`). |
| 7 | Расширенный Playwright-прогон (`tests/*_browser.py`) | **WARN** | 25 файлов, 128 passed, 0 failed, 1 skipped по последнему результату каждого сценария. Включены 25 обязательных. Единственный пропуск — отключённый HydroSHEDS. |
| 8 | Живая браузерная приёмка (`browser` subagent) | **PASS** | Все 4 сквозных сценария на `127.0.0.1:8182`, `0` ошибок консоли JS, сохранён дизайн главной `3.2` и тёмная тема Folium. |
| 9 | Производительность (`GZip=9` vs `GZip=4`, 50–200 VU) | **WARN** | Семь подтверждённых адресов в двух локальных отчётах. GZip 4 снизил CPU на 8,7–23 п.п. При 200 VU одна ошибка, P95 около 5,93 с. Допустимая нагрузка production не определена. |
| 10 | Качество геоданных и лицензионные инварианты | **WARN** | 8 pass, 1 warn, 0 fail. Пропуск preschool_places за 2025 год сохранён, скрытые регионы и HydroSHEDS отключены. |
| 11 | Безопасность (авторизация, CSRF, роли, XSS, rate-limit) | **PASS** | Обязательная авторизация сохранена, 149-ФЗ `content_reports` и 152-ФЗ `privacy_requests` сохранены, `test_security*` и `test_legal*` пройдены. |
| 12 | CI/CD (single-build Docker, docs fast-path, Playwright CI) | **PASS** | Локальные проверки workflow и классификатора прошли. Для разрешения обновления отдельно сверить CI, обязательный Playwright, smoke на IMAGE_ID и GHCR по одному SHA. У f6202cf CI провален. |
| 13 | Non-Root Docker (`10001:10001`), `--read-only`, миграция тома `0:0` | **PASS** | На временном legacy-томе воспроизведён exit 77, затем работа 10001:10001 с read-only rootfs после явной миграции. Локально использован кэшированный базовый образ из-за DNS Docker Hub. Производственный том не проверялся. |
| 14 | Резервное копирование и аварийное восстановление (DR) | **PASS** | SQLite Backup API, `scripts/backup_sqlite.py`, актуализированы [operations.md](operations.md) и [disaster-recovery.md](disaster-recovery.md) с инструкцией миграции прав `0:0 → 10001:10001`. |
| 15 | Юридическая готовность оператора ПДн (152-ФЗ, ЮФУ) | **FAIL** | Документы `/privacy`, `/terms`, `/consent` в статусе черновика (`public_launch_ready=false`); требуется утверждение оператором ЮФУ ([legal/university-approval.md](legal/university-approval.md)). |
| 16 | Инфраструктура удалённого деплоя (`*.r61.net` / Portainer) | **NOT VERIFIED** | Ранее отмечено истечение сертификата *.r61.net. Текущее состояние не проверялось. До подтверждения штатного TLS инфраструктурой ЮФУ обновление отложить. |

## 3. Обязательные блокирующие условия перед открытием для широкой аудитории

1. **Согласование оператора ПДн (ЮФУ) и утверждение комплекта 152-ФЗ:** заполнение реквизитов оператора (`GEOATLAS_OPERATOR_*`), утверждение документов и перевод `GEOATLAS_LEGAL_STATUS=approved`.
2. **Обновление TLS-сертификата `*.r61.net`** и ручная миграция прав legacy-тома `geoatlas_data` (`0:0 → 10001:10001`) через `scripts/migrate_volume_permissions.py` перед переходом production на образ `3.8.0`.
3. **Лицензионные ограничения:** `GEOATLAS_HYDROLOGY_ENABLED=0` (HydroSHEDS v1) и скрытые регионы (`russia`, `adygey`, `volgograd`, `astrakhan`, `stavropol`) остаются отключёнными.

Связанные отчёты: [release/geoatlas-3.8.0.md](release/geoatlas-3.8.0.md), [ci-cd.md](ci-cd.md), [geographic-context.md](geographic-context.md), [accessibility-validation.md](accessibility-validation.md), [performance-benchmark.md](performance-benchmark.md), [security-validation.md](security-validation.md), [disaster-recovery.md](disaster-recovery.md), [operations.md](operations.md).
