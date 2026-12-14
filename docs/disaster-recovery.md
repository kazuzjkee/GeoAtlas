# GeoAtlas 3.6.0 — Disaster Recovery, Backup Verification & Portainer Runbook

**Дата репетиции DR:** 13.12.2026
**Проверенный образ:** локальная сборка `geoatlas:stage5b-360` (`APP_VERSION=3.6.0`, `linux/amd64`)
**Изоляция:** репетиция выполнена на временном Docker volume `geoatlas_dr_tmp_*`; боевой volume `geoatlas_data` и каталог резервных копий хоста `geoatlas_backups` не затрагивались.

## 1. Итоги репетиции аварийного восстановления (16 шагов)

1. **Инициализация и наполнение исходного контейнера (`v9`):**
   - Холодный старт в свежем Docker volume до готовности `/api/health` (`200`): **`0.66 с`** (`1.16 с` на первом холодном старте образа).
   - Подтверждены применённые миграции `schema_migrations = [1..9]`, созданы синтетические пользователи, учебная группа, задание, сдача, опубликованная пользовательская карта (`user_maps`) и статистические наборы.
2. **Горячее резервное копирование при работающем приложении (`scripts/backup_sqlite.py`):**
   - Время создания проверенной копии через SQLite Online Backup API: **`0.188 с`**.
   - Состав архива: `619,903 B` (`618,496 B` SQLite `.db`, `743 B` JSON-манифест с SHA-256, `664 B` `-maps.tar.gz`).
3. **Автономная проверка копии до восстановления:**
   - Read-only `verify_integrity`, `verify_restore` и `verify_maps_restore`: **PASSED** (совпадение контрольных сумм SHA-256, `0` нарушений `stat_sets`).
4. **Восстановление на чистый временный volume (`geoatlas_dr_tmp_*`):**
   - Время восстановления БД и `user_maps`: **`0.553 с`**.
   - Проверки на восстановленной БД: `PRAGMA integrity_check = ok`, `PRAGMA foreign_key_check = []`, `schema_migrations max = 9`, несогласованных `stat_sets` — `0` строк.
5. **Запуск нового контейнера на восстановленном volume и проверка паритета:**
   - Старт нового контейнера и повторный идемпотентный `db.init_db()`: **`0.65 с`**.
   - Проверены ответы `200`: `/api/health/live`, `/api/user-maps/{slug}/geometry`, `/api/user-maps/{slug}/statistics`, `/api/admin/system-health` (`app_version=3.6.0`, `backup_status=verified_copy`), `/api/admin/overview`.
   - Итог по содержимому: **100% побайтный паритет SHA-256** всех таблиц SQLite и каталогов `user_maps`.

## 2. Регламент безопасного обновления Production через Portainer

> [!IMPORTANT]
> До обновления истёкшего TLS-сертификата на домене `*.r61.net` (истёк `12.12.2026`) доступ к Portainer по HTTPS неработоспособен с публичных клиентов; до продления сертификата операции выполняются локально администратором сервера по SSH/Docker CLI по тем же шагам.

1. **Выберите неизменяемый SHA-тег образа из GHCR** (предпочтительнее плавающего `:main`):
   - `ghcr.io/kazuzjkee/geoatlas:sha-<7-символов-коммита>` (публикуется workflow `Build and Publish Docker Image` только после прохождения `docker_smoke.py`).
2. **Создайте горячую резервную копию до остановки контейнера:**
   ```bash
   docker exec geoatlas_app python /app/scripts/backup_sqlite.py
   ```
   Убедитесь, что в журнале команды/в `/api/admin/system-health` статус резервной копии — `verified_copy`, а файлы `.db`, `.json` и `-maps.tar.gz` сохранены вне контейнера (в смонтированном каталоге хоста).
3. **Обновите образ в стеке Portainer (или `docker compose pull && docker compose up -d`):**
   - Убедитесь, что используются существующие именованные volume `geoatlas_data` (`/app/data`) и каталог геоданных без флага `-v` и без пересоздания volume!
   - Убедитесь, что сохранены параметры окружения production (включая `GEOATLAS_HYDROLOGY_ENABLED=0` при отсутствии лицензии HydroSHEDS и `GEOATLAS_REGISTRATION_ENABLED`).
4. **Проверьте здоровье после старта:**
   - Liveness: `GET /api/health/live` → `200 {"status": "ok"}`.
   - Readiness: `GET /api/health` → `200 {"status": "ok"}`.
   - В панели администратора `/admin` → `🩺 Мониторинг`: проверьте `app_version = 3.6.0`, `sqlite_ok = true`, `geodata_available = true`.

## 3. Порядок отката приложения и восстановления БД

### Вариант А — Совместимая схема БД (откат только образа)
Миграция `v9` (`3.6.0_perf_indexes`) добавляет только индексы (`CREATE INDEX IF NOT EXISTS`) и не изменяет формат таблиц `v8`, поэтому при необходимости образ можно вернуть на предыдущий неизменяемый тег (`ghcr.io/kazuzjkee/geoatlas:sha-b290d20`) без модификации `geoatlas.db`.

### Вариант Б — Полный откат контейнера и восстановление БД из копии
1. Остановите контейнер приложения (без удаления volume `geoatlas_data`).
2. Скопируйте проверенную резервную копию (`.db` и при наличии `-maps.tar.gz`) во временный рабочий каталог и проверьте её контрольную сумму SHA-256 по файлу `.json`.
3. Выполните восстановление при остановленном приложении:
   ```bash
   python scripts/backup_sqlite.py --restore <путь_к_проверенному.db> --target /app/data/geoatlas.db
   ```
   При наличии `-maps.tar.gz` распакуйте каталог пользовательских карт в `/app/data/user_maps` (с проверкой SHA-256).
4. Удалите осиротевшие `-wal`/`-shm` файлы от остановленного несовместимого процесса перед запуском.
5. Запустите стабильный тег образа, дождитесь `GET /api/health` = `200` и проверьте целостность через `/admin` → `🩺 Мониторинг`.

## 4. Особенности восстановления для не-root контейнеров (3.8.0+)

- При восстановлении резервной копии на новый или существующий volume для образов `3.8.0+` (`USER 10001:10001`, `read_only: true`) убедитесь, что владелец и права в `/app/data` и `/app/backups` приведены к `10001:10001` (`0750` для каталогов, `0640` для файлов).
- Если после переноса файлов хоста или при обновлении со старых `0:0` volumes владелец остался `root`, контейнер завершится при старте с кодом `77` (`scripts/entrypoint_check.py`).
- Для исправления **через веб-интерфейс Portainer без SSH** (одноразовый контейнер `geoatlas_volume_migrator` с `--dry-run --require-existing-db`, затем `--require-existing-db --backup-first --verify-nonroot`, либо профиль `COMPOSE_PROFILES=migrate`) используйте пошаговую инструкцию в [operations.md](operations.md).
- При наличии доступа к Docker CLI на хосте выполните:
  ```bash
  docker run --rm --network none --user 0:0 \
    --read-only --tmpfs /tmp:rw,noexec,nosuid,size=256m \
    --cap-drop ALL --cap-add CHOWN --cap-add FOWNER --cap-add DAC_OVERRIDE --cap-add SETUID --cap-add SETGID \
    --mount type=volume,source=<restore_data_volume>,target=/app/data \
    --mount type=volume,source=<restore_backup_volume>,target=/app/backups \
    ghcr.io/kazuzjkee/geoatlas:sha-<проверенный-коммит> \
    python /app/scripts/migrate_volume_permissions.py --require-existing-db --backup-first --verify-nonroot /app/data /app/backups
  ```
