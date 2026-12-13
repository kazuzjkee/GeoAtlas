# Модель базы данных GeoAtlas (SQLite WAL, миграции v1–v9)

База данных `geoatlas.db` работает на **SQLite** в режиме **`PRAGMA journal_mode=WAL`**, **`PRAGMA synchronous=NORMAL`**, **`PRAGMA temp_store=MEMORY`**, **`PRAGMA busy_timeout=10000`** (`db.py`). Читающие запросы выполняются через lock-free `_read_conn()`, а модификации и версионирование — в транзакциях `BEGIN IMMEDIATE`.

## 1. Реестр миграций (`SCHEMA_MIGRATIONS` в `db.py`)

Все миграции выполняются пошагово и транзакционно через `_exec_sql_statements()` (без автокоммитного `executescript()`) с фиксацией в таблице `schema_migrations(version PK, name, applied_at)` и откатом при ошибке:

| Версия | Идентификатор | Содержание изменений |
| --- | --- | --- |
| `1` | `2.3.1_core_and_lab_projects` | Поля верификации `users`, таблица `lab_projects` и индексы |
| `2` | `2.3.1_lab_and_error_indexes` | Таблицы мониторинга и аудита `app_error_events`, `audit_log`, базовые индексы |
| `3` | `2.3.2_education` | Образовательный контур: `edu_groups`, `edu_members`, `edu_invites`, `edu_assignments`, `edu_assignment_versions`, `edu_submissions`, `edu_reviews`, `edu_notifications` |
| `4` | `2.3.2_education_work` | Черновики привязки работы студента к заданию (`edu_work`) |
| `5` | `3.0.0_edu_atlases` | Учебные атласы: `edu_atlases`, `edu_atlas_versions`, `edu_atlas_assignments`, `edu_atlas_progress` |
| `6` | `3.0.0_rc2_legal_compliance` | Соответствие 152-ФЗ: `legal_document_versions`, `user_consents`, `privacy_requests`, `user_privacy_prefs`, `content_reports`, `content_restrictions` |
| `7` | `3.1.1_persistent_user_maps` | Постоянный Map Manager: `user_maps`, `user_map_versions` |
| `8` | `3.4.0_statistics` | Data Manager (`geo_statistics.py`): `stat_sets`, `stat_versions`, `stat_sources`, `stat_indicators`, `stat_matches`, `stat_values`, `stat_events` |
| `9` | `3.6.0_perf_indexes` | Индексы производительности: `idx_user_sessions_time`, `idx_telemetry_created_type`, `idx_results_leaderboard` |

## 2. Предметные ER-диаграммы

### 2.1. Пользователи, авторизация и правовые согласия (152-ФЗ)

```mermaid
erDiagram
    users ||--o{ user_sessions : "имеет сессии"
    users ||--o{ user_consents : "подтверждает"
    users ||--o{ privacy_requests : "подаёт"
    users ||--o| user_privacy_prefs : "настраивает"
    users ||--o{ content_reports : "отправляет"
    legal_document_versions ||--o{ user_consents : "версия документа"

    users {
        INTEGER id PK
        TEXT email UK
        TEXT password_hash
        TEXT role
        INTEGER email_verified
    }
    user_sessions {
        TEXT token_hash PK
        INTEGER user_id FK
        REAL created_at
        REAL expires_at
    }
    legal_document_versions {
        TEXT doc_key PK
        TEXT version PK
        TEXT status
        TEXT content_sha256
    }
    user_consents {
        INTEGER id PK
        INTEGER user_id FK
        TEXT doc_key
        TEXT doc_version
        TEXT status
        TEXT doc_sha256
    }
```

### 2.2. Образовательные процессы (`Education`, v3–v4)

```mermaid
erDiagram
    users ||--o{ edu_groups : "владеет"
    edu_groups ||--o{ edu_members : "содержит"
    users ||--o{ edu_members : "состоит"
    edu_groups ||--o{ edu_invites : "выдаёт коды"
    edu_groups ||--o{ edu_assignments : "назначает"
    edu_assignments ||--o{ edu_assignment_versions : "версии условий"
    edu_assignments ||--o{ edu_work : "черновики"
    edu_assignments ||--o{ edu_submissions : "неизменяемые сдачи"
    edu_submissions ||--o{ edu_reviews : "проверки преподавателя"
    users ||--o{ edu_notifications : "уведомления"
```

### 2.3. Пользовательские проекты, результаты и телеметрия

```mermaid
erDiagram
    users ||--o{ lab_projects : "сохраняет исследования"
    users ||--o{ results : "результаты практикума"
    users ||--o{ telemetry_events : "события использования"

    lab_projects {
        INTEGER id PK
        INTEGER user_id FK
        TEXT title
        TEXT region
        TEXT state_json
        REAL updated_at
    }
    results {
        TEXT submission_id PK
        TEXT email
        TEXT region
        INTEGER score
        INTEGER accuracy
        INTEGER is_exam
    }
```

### 2.4. Учебные атласы (`GeoAtlas Edu`, v5)

```mermaid
erDiagram
    users ||--o{ edu_atlases : "создаёт"
    edu_atlases ||--o{ edu_atlas_versions : "снимки версий"
    edu_atlases ||--o{ edu_atlas_assignments : "назначается"
    edu_groups ||--o{ edu_atlas_assignments : "получает"
    edu_atlases ||--o{ edu_atlas_progress : "главы"
    users ||--o{ edu_atlas_progress : "прогресс чтения"
```

### 2.5. Map Manager — постоянные пользовательские карты (v7)

```mermaid
erDiagram
    user_maps ||--o{ user_map_versions : "версии публикаций"

    user_maps {
        TEXT id PK
        TEXT slug UK
        TEXT title
        TEXT status
        INTEGER current_version
    }
    user_map_versions {
        TEXT map_id PK_FK
        INTEGER version PK
        TEXT status
        TEXT geometry_path
        TEXT sha256
        INTEGER object_count
        TEXT crs
        INTEGER rights_confirmed
    }
```

### 2.6. Data Manager — версионированная статистика (v8)

```mermaid
erDiagram
    stat_sets ||--o{ stat_versions : "история версий"
    stat_versions ||--o| stat_sources : "источник и права"
    stat_versions ||--o{ stat_indicators : "показатели"
    stat_versions ||--o{ stat_matches : "сопоставление ОКТМО"
    stat_indicators ||--o{ stat_values : "числовые значения"
    stat_sets ||--o{ stat_events : "журнал публикаций и откатов"

    stat_sets {
        INTEGER id PK
        TEXT region UK
        TEXT title UK
        INTEGER active
        INTEGER revision
    }
    stat_versions {
        INTEGER id PK
        INTEGER dataset FK
        INTEGER base
        TEXT geography
        TEXT state
    }
    stat_values {
        INTEGER version PK_FK
        TEXT code PK_FK
        TEXT territory PK
        INTEGER year PK
        REAL value
        TEXT quality
    }
```

## 3. Ключевые ограничения, индексы и версионирование

- **Уникальность и целостность:** `UNIQUE(region, title)` в `stat_sets`, `UNIQUE(slug)` в `user_maps`, составные первичные ключи `(doc_key, version)`, `(map_id, version)`, `(version, code, territory, year)` в `stat_values`; внешние ключи `REFERENCES` с `ON DELETE CASCADE` для версий карт и явной проверкой `PRAGMA foreign_keys=ON` в `geo_statistics.py`.
- **Версионирование без потери истории:** учебные задания (`edu_assignment_versions`), атласы (`edu_atlas_versions` + оптимистическая блокировка `draft_rev`), карты (`user_map_versions`) и статистика (`stat_versions` + `stat_events`) хранят историю изменений; откат статистики переключает указатель `stat_sets.active` на предыдущую проверенную версию без удаления данных.
- **Ключевые индексы производительности:** `idx_lab_projects_user`, `idx_user_consents_user`, `idx_user_maps_status`, `stat_history`, `stat_series`, `stat_local`, а также добавленные в `v9` `idx_user_sessions_time`, `idx_telemetry_created_type` и `idx_results_leaderboard` (подтверждены `EXPLAIN QUERY PLAN` в `tests/test_performance_audit.py`).
