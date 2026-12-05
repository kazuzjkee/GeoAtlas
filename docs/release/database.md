# База данных и миграции GeoAtlas 3.0 RC

Платформа использует **SQLite** в режиме **WAL (`journal_mode=WAL`, `synchronous=NORMAL`)** с внешними ключами и версионированной схемой миграций (`db.py`).

## 1. ER-диаграмма ключевых таблиц

```mermaid
erDiagram
    users ||--o{ user_sessions : has
    users ||--o{ results : submits
    users ||--o{ lab_projects : owns
    users ||--o{ edu_groups : owns
    edu_groups ||--o{ edu_members : contains
    users ||--o{ edu_members : joins
    edu_groups ||--o{ edu_invites : issues
    edu_groups ||--o{ edu_assignments : hosts
    edu_assignments ||--o{ edu_assignment_versions : versions
    edu_assignments ||--o{ edu_submissions : receives
    edu_submissions ||--o{ edu_reviews : graded_by
    users ||--o{ edu_atlases : authors
    edu_atlases ||--o{ edu_atlas_versions : snapshots
    edu_groups ||--o{ edu_atlas_assignments : assigns
    edu_atlases ||--o{ edu_atlas_assignments : targets
    users ||--o{ edu_atlas_progress : tracks
    edu_atlases ||--o{ edu_atlas_progress : chapter
```

## 2. Реестр миграций (`SCHEMA_MIGRATIONS`)

Миграции выполняются транзакционно и идемпотентно при запуске `db.init_db()`:

| Версия | Идентификатор | Содержание изменений |
| --- | --- | --- |
| `1` | `2.3.1_core_and_lab_projects` | Столбцы верификации и срока условий в `users`; таблица `lab_projects` (`owner`, `region`, `state_json`, лимиты) и индексы |
| `2` | `2.3.1_lab_and_error_indexes` | Таблицы мониторинга и аудита (`app_error_events`, `audit_log`), индексы производительности |
| `3` | `2.3.2_education` | `edu_groups`, `edu_members`, `edu_invites`, `edu_assignments`, `edu_assignment_versions`, `edu_submissions`, `edu_reviews`, `edu_notifications` |
| `4` | `2.3.2_education_work` | Таблица черновиков привязки исследования студента к заданию (`edu_work`) |
| `5` | `3.0.0_edu_atlases` | `edu_atlases`, `edu_atlas_versions`, `edu_atlas_assignments`, `edu_atlas_progress` и индексы для GeoAtlas Edu |

## 3. Конкурентность и изоляция транзакций

- Запись выполняется с блокировкой `BEGIN IMMEDIATE` (`_transaction()` в `education_store.py`, `atlas_store.py`, `_lock` в `db.py`), исключая гонки при параллельных обновлениях и публикации версий (в `atlas_store.py` дополнительно используется оптимистическая проверка `draft_rev`, возвращающая HTTP 409 при конфликте).
- Операции чтения в `atlas_store.py` (`list_library`, `get_atlas_detail`, `get_atlas_version`, `list_student_assigned_atlases`, `get_atlas_group_progress` и быстрая проверка `ensure_demo_atlases`) используют неблокирующее WAL-подключение `_read_conn()`, устраняя сериализацию на блокировке записи.

## 4. Резервное копирование и восстановление

- Утилита `scripts/backup_sqlite.py` (вызывающая `backup_service.py`) применяет нативный **SQLite Backup API (`sqlite3.Connection.backup`)**, который корректно захватывает страницы из WAL без остановки сервера.
- После создания файла `geoatlas-backup-<timestamp>.db` автоматически выполняются:
  1. `PRAGMA integrity_check` в режиме `mode=ro&immutable=1`;
  2. тестовое восстановление во временный файл во избежание повреждённых копий;
  3. сохранение манифеста `.json` и очистка старых копий этого механизма по сроку `--retention-days` (1–3650).
- Регламент безопасного обновления `v4 → v5` и восстановления из резервной копии приведён в [deployment.md](deployment.md) и [../operations.md](../operations.md).
