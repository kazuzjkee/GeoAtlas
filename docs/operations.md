# Эксплуатация GeoAtlas

## Ручное обновление 3.8.0 через Portainer

1. Дождитесь подтверждения исправного TLS от инфраструктуры ЮФУ. При предупреждении браузера остановитесь. Зафиксируйте digest предыдущего образа, имя стека, переменные без публикации их значений и источники обоих подключений. Выберите SHA с зелёными CI, Playwright и Docker smoke. Образы 50a78d0 и f6202cf не подходят.
2. Подготовьте окно обслуживания. Приостановите публикацию карт и запись данных, включая планировщик backup. Создайте согласованный комплект, скопируйте за пределы сервера, проверьте восстановление и миграцию на отдельном томе по командам ниже. До конца операции не разрешайте новые записи.
3. Остановите приложение и остальные процессы записи. Для старых томов выполните раздел «Обновления безопасности контейнера» ниже до смены образа. Проверьте реальные имена томов. При отсутствии прежней базы, недоступности файла или неизвестном владельце прервите обновление.
4. В существующем Stack сохраните все привязки и параметры. Сверьте настройки с docker-compose.yml, включая read_only, tmpfs, cap_drop и no-new-privileges. Установите GEOATLAS_IMAGE_TAG в проверенный sha-тег, выполните Update the stack с повторным получением образа. Не создавайте другой Stack.
5. Сверьте digest, состояние healthcheck, /api/health и мониторинг администратора (3.8.0 и полный SHA). Сравните число пользователей, результатов, проектов и опубликованных карт, проверьте вход, обе карты, статистику, задания и резервирование. Проверьте журналы. Только после приёмки возобновите запись и расписание.
6. При сбое сохраните журналы и остановите запись. Возвращайте прежний digest только при подтверждённой совместимости с v10 и текущими правами. Иначе восстановите проверенный комплект v9 вместе с ресурсами карт в отдельные тома и согласуйте переключение. Сохраните исходные тома и учтите записи после точки восстановления.

## Команды перед обновлением в Portainer

Все блоки выполняются в одной защищённой оболочке Bash на Docker-хосте. Подставьте проверенный digest. До миграции используйте скрипт работающей версии и её UID. Для копии задайте новый каталог, чтобы политика хранения не удалила старые файлы.

```bash
set -euo pipefail
umask 077
IMAGE='ghcr.io/kazuzjkee/geoatlas@sha256:<проверенный-digest>'
docker pull "$IMAGE"
DATA_VOLUME=$(docker inspect geoatlas_app --format '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Name}}{{end}}{{end}}')
BACKUP_VOLUME=$(docker inspect geoatlas_app --format '{{range .Mounts}}{{if eq .Destination "/app/backups"}}{{.Name}}{{end}}{{end}}')
test -n "$DATA_VOLUME" && test -n "$BACKUP_VOLUME" && test "$DATA_VOLUME" != "$BACKUP_VOLUME" || exit 1
docker volume inspect "$DATA_VOLUME" "$BACKUP_VOLUME" --format '{{.Name}}'
docker exec geoatlas_app test -s /app/data/geoatlas.db
PRE="/app/backups/pre380-$(date -u +%Y%m%dT%H%M%SZ)"
OUT=$(mktemp -d /secure/geoatlas-pre380.XXXXXXXX)
docker exec -e GEOATLAS_BACKUP_DIR="$PRE" geoatlas_app python /app/scripts/backup_sqlite.py
docker cp "geoatlas_app:$PRE/." "$OUT/"
cd "$OUT"
```

Если используются bind mounts или отсутствует отдельный том /app/backups, остановитесь и согласуйте фактические пути с оператором. Каталог /secure должен существовать и быть закрытым.

Успешное завершение означает, что SQLite Backup API создал согласованную копию с учётом WAL, `integrity_check` прошёл, а SQLite и постоянные ресурсы импортированных карт были восстановлены и проверены во временных каталогах. Три файла (`.db`, `.json`, `-maps.tar.gz`) уже находятся в защищённом каталоге хоста. Если доступен только терминал контейнера Portainer, создайте копию там и выгрузите три файла через `docker cp` из `/app/backups` (после обновления Compose) либо `/app/data/backups` (старый стек).

```bash
cd "$OUT"
BACKUP_FILE=$(ls -t geoatlas-backup-*.db | head -1)
test -f "$BACKUP_FILE" && test -f "${BACKUP_FILE%.db}.json" && test -f "${BACKUP_FILE%.db}-maps.tar.gz"
sha256sum "$BACKUP_FILE" > "${BACKUP_FILE}.sha256"
sha256sum "${BACKUP_FILE%.db}-maps.tar.gz" > "${BACKUP_FILE%.db}-maps.tar.gz.sha256"
```

Перед запуском миграций проверьте восстановление **только на новом временном volume**. Следующий блок использует экспортированный файл из текущего каталога, не подключает рабочий volume и не публикует порт:

```bash
# Отдельные копии для чтения UID 10001, оригиналы остаются закрытыми.
STAGE=$(mktemp -d "$OUT/staging.XXXXXXXX")
install -o 10001 -g 10001 -m 0400 "$BACKUP_FILE" "${BACKUP_FILE%.db}.json" "${BACKUP_FILE%.db}-maps.tar.gz" "$STAGE/"
cd "$STAGE"
RESTORE_VOLUME="geoatlas_restore_${STAGE##*.}"
if docker volume inspect "$RESTORE_VOLUME" >/dev/null 2>&1; then exit 1; fi
docker volume create "$RESTORE_VOLUME"
docker run --rm -i --network none --read-only --tmpfs /tmp:rw,nosuid,noexec,size=256m \
  --mount "type=volume,source=$RESTORE_VOLUME,target=/app/data" \
  --mount "type=bind,source=$PWD/$BACKUP_FILE,target=/restore/source.db,readonly" \
  --mount "type=bind,source=$PWD/${BACKUP_FILE%.db}.json,target=/restore/manifest.json,readonly" \
  --mount "type=bind,source=$PWD/${BACKUP_FILE%.db}-maps.tar.gz,target=/restore/maps.tar.gz,readonly" \
  "$IMAGE" python - <<'PY'
import asyncio
import json
from pathlib import Path
import shutil
import sqlite3
import tarfile
import backup_service

source = Path('/restore/source.db')
assert backup_service.verify_integrity(source)
assert backup_service.verify_restore(source)
manifest = json.loads(Path('/restore/manifest.json').read_text())
assert backup_service.verify_maps_restore(Path('/restore/maps.tar.gz'), manifest['maps_files'], source)
original = sqlite3.connect(f'{source.resolve().as_uri()}?mode=ro&immutable=1', uri=True)
restored = sqlite3.connect('/app/data/geoatlas.db')
original_count = original.execute('SELECT COUNT(*) FROM results').fetchone()[0]
original.backup(restored)
restored.close()
original.close()

maps_root = Path('/app/data/user_maps')
maps_root.mkdir(parents=True, exist_ok=True)
with tarfile.open('/restore/maps.tar.gz', 'r:gz') as archive:
    for member in archive.getmembers():
        target = maps_root / member.name
        assert member.isfile() and target.resolve().is_relative_to(maps_root.resolve())
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.extractfile(member) as input_file, target.open('wb') as output_file:
            shutil.copyfileobj(input_file, output_file)

import server
async def start_once():
    async with server.lifespan(server.app):
        pass
asyncio.run(start_once())
asyncio.run(start_once())  # повтор миграций должен быть безопасен

check = sqlite3.connect('/app/data/geoatlas.db')
assert check.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
assert check.execute('PRAGMA foreign_key_check').fetchall() == []
assert check.execute('SELECT name FROM schema_migrations WHERE version=10').fetchone() == ('3.8.0_technical_feedback',)
assert check.execute('SELECT COUNT(*) FROM results').fetchone()[0] >= original_count
check.close()
print('Восстановление и повторные миграции: OK')
PY
```

После проверки сохраните временный volume до завершения релиза для разбора, затем удалите его отдельно по согласованному регламенту. Рабочий `geoatlas_data` не удаляйте. Проверка не подменяет репетицию legacy-импорта, если на действующем хосте есть отдельные legacy JSON: их наличие и перенос в тестовый набор нужно согласовать до обновления.

## Проверка сетевого доступа и proxy headers

`docker-compose.yml` публикует `8067:8000` без привязки к loopback, а `Dockerfile` и `docker-compose.yml` ограничивают доверенные прокси переменной `FORWARDED_ALLOW_IPS` (по умолчанию `127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16`). До обновления оператор должен подтвердить фактическую изоляцию порта правилами хоста/сети ЮФУ и при необходимости сузить `FORWARDED_ALLOW_IPS` до конкретного адреса reverse proxy. Не подставляйте вымышленные адреса.

## Исторический чек-лист GeoAtlas 3.0 (миграция v4 → v5 и HydroSHEDS)

1. **Обязательное резервное копирование рабочей БД**: до обновления контейнера в Portainer выполните `python /app/scripts/backup_sqlite.py --retention-days 30` на действующем volume `/app/data`, выгрузите `.db`, `.json` и `.sha256` во внешнее защищённое хранилище и проверьте восстановление на временном volume. **Не запускайте миграции или тесты на рабочей пользовательской SQLite.**
2. **Проверка миграции `v4 -> v5`**: убедитесь на копии, что `schema_migrations` содержит версию `5` (`3.0.0_edu_atlases`), созданы `edu_atlases`, `edu_atlas_versions`, `edu_atlas_assignments`, `edu_atlas_progress`, сохранены старые записи и режим `WAL`.
3. **Юридический статус и установка `HydroSHEDS v1`**:
   - Производный архив `geodata/hydrology/hydro_local_v1.json.gz` (2 133 274 байта) **не входит** в публичный образ GHCR и Git.
   - По условиям **HydroSHEDS v1 License Agreement** (для `HydroBASINS v1.c` и `HydroRIVERS v1.0`) отключение кнопки скачивания GeoJSON само по себе недостаточно для публичного перераспределения без передачи лицензионного соглашения конечным пользователям.
   - При наличии подтверждения оператора/правообладателя смонтируйте проверенный каталог в отдельный read-only том `-v /host/hydro:/app/geodata/hydrology:ro` (не скрывая `/app/data`) и установите `GEOATLAS_HYDROLOGY_ENABLED=1`. При отсутствии ресурса главы атласов и `/hydrology` автоматически отображают ограничение и альтернативные материалы (реки и водоёмы OSM / DSM).

```bash
docker inspect geoatlas_app --format '{{json .NetworkSettings.Ports}}'
ss -ltn '( sport = :8067 )'
# С отдельного разрешённого тестового узла вне сети reverse proxy:
curl -sS --connect-timeout 5 -o /dev/null -w '%{http_code}\n' http://<публичный-IP-хоста>:8067/api/health
```

`200` на прямом адресе означает, что порт открыт в обход proxy и выпуск нужно остановить. Таймаут/отказ соединения подтверждает только результат с данного тестового узла; проверьте также правила firewall/NAT. На согласованном staging-стеке отправьте запрос напрямую с тестовым `X-Forwarded-For: 198.51.100.42` и сравните адрес в журнале Uvicorn с реальным источником. При текущем `*` подменённый адрес может быть принят от любого доступного клиента. Ограничение `--forwarded-allow-ips` конкретными IP выполняйте только после получения списка у инфраструктуры ЮФУ; сам выпуск не меняет сетевую конфигурацию.

## Резервирование SQLite

Рабочая БД находится в Docker volume `geoatlas_data` по пути `/app/data/geoatlas.db`. Новая конфигурация монтирует отдельный `geoatlas_backups` в `/app/backups`. При работающем контейнере запустите:

```bash
docker exec geoatlas_app python /app/scripts/backup_sqlite.py --retention-days 30
```

Утилита использует SQLite Backup API для согласованного снимка БД в режиме WAL, архивирует постоянные ресурсы импортированных карт, сверяет SHA-256, выполняет `PRAGMA integrity_check` и пробное восстановление БД и карт в отдельных временных каталогах. Копия состоит из `.db`, `.json` и `-maps.tar.gz`. Файлы старше заданного срока удаляются **только** если они созданы этой утилитой и имеют её служебный файл. Существующие копии других механизмов не затрагиваются. Для другого каталога задайте `GEOATLAS_BACKUP_DIR` вне `/app/public` и в доступном контейнеру хранилище. Срок хранения задаётся аргументом `--retention-days` или `GEOATLAS_BACKUP_RETENTION_DAYS` (1–3650 дней; стандартно 30).

В Portainer Stack для ежедневного запуска в 03:00 Europe/Moscow установите `COMPOSE_PROFILES=backups`, `GEOATLAS_BACKUP_SCHEDULE=daily` и `GEOATLAS_BACKUP_RETENTION_DAYS=30`, затем обновите Stack с сохранением обоих volumes. Проверьте контейнер сервиса `backup`, его журнал после первого запуска и наличие трёх файлов в `geoatlas_backups`. Переменная `GEOATLAS_BACKUP_SCHEDULE` сообщает панели о заявленном расписании; фактическое выполнение подтверждается журналом и датой копии. При использовании старого Stack без отдельного сервиса настройте cron на хосте: `0 3 * * * docker exec geoatlas_app python /app/scripts/backup_sqlite.py --retention-days 30`. Регулярно вывозите все три файла на отдельное защищённое хранилище; локальный volume не защищает от потери хоста. Не отправляйте персональные данные во внешний сервис без разрешения. Права на копии ограничьте доступом оператора.

Перед обновлением создайте отдельную проверенную копию и сохраните её вне volume. На временной копии рабочего набора проверьте запуск нового образа и миграции; не используйте production-БД для репетиции. `db.init_db()` выполняет совместимые повторяемые миграции при запуске. Сверьте число ожидаемых таблиц, статус SQLite в панели и логи миграции.

## Обновление и восстановление

1. Проверьте успешные CI, Docker smoke и опубликованный SHA/digest образа. Сохраните текущий digest и проверенную копию БД. В Portainer Stack проверьте наличие обязательных переменных по `.env.example` без вывода секретов. Обновляйте образ через Pull and redeploy, сохраняя `geoatlas_data`; не выбирайте удаление volume.
2. Откройте логи контейнера в Portainer или выполните `docker logs geoatlas_app --tail 200`. При сбое запуска проверьте полный traceback. Healthcheck контейнера запрашивает `/api/health`, который проверяет доступность БД и базовой схемы. В админ-панели проверьте SQLite, георесурсы, WorldCover и дату последней копии.
3. Проверьте главную страницу, вход и выход, региональные карты с реками и водоёмами, обе версии WorldCover, сохранение учебного результата и доступ только администратора к техническому мониторингу. Карта России пока отключена. Проверку SMTP проведите тестовым письмом для регистрации или восстановления пароля.
4. При сбое сначала сохраните текущий volume и логи для разбора. Остановите приложение до замены БД. Восстановление делайте из проверенной копии в **новый временный volume/каталог**, проверяя `PRAGMA integrity_check` и запуск нужного образа. После подтверждения выполните перенос по согласованному плану обслуживания. Не подменяйте файл `geoatlas.db` в работающем контейнере: рядом может существовать WAL. Не удаляйте прежнюю БД и копии до завершения проверки.
5. Для отката образа выберите сохранённый digest, а не подвижный тег `main`. Старый код может не понимать новую схему: сначала проверьте совместимость на копии. При несовместимости восстановите соответствующую версию БД в отдельном volume и согласуйте потерю записей, созданных после копии. Автоматического отката и production deployment нет.

SMTP настраивается переменными `MAIL_PROVIDER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `SMTP_USE_TLS`; значения держите только в защищённых настройках Portainer. Проверяйте доставку и логи без публикации кода письма и адресов пользователей. Отдельно согласуйте с владельцем расписание, внешний носитель, срок хранения, RPO/RTO, доступ к Portainer/GHCR и лицензии геоданных; это нельзя подтвердить из репозитория.

## Статистические данные с версии 3.4.0

Перед обновлением сделайте штатную копию. Миграция 8 добавляет семь таблиц в ту же БД. Настройки volume и окружения прежние. SQLite Backup API сохраняет версии, источники, отчёты, сопоставления, значения и события вместе. Для данных Map Manager нужен и согласованный архив карт. Исходные таблицы храните отдельно согласно условиям источника.

После пробного восстановления в изолированном каталоге проверьте целостность и результат запроса к восстановленной БД. Для наборов с действующей публикацией он должен вернуть ноль строк.

```sql
SELECT s.id FROM stat_sets s
LEFT JOIN stat_versions v ON v.id = s.active AND v.dataset = s.id
LEFT JOIN stat_sources t ON t.version = v.id
WHERE s.active IS NOT NULL AND
      (v.id IS NULL OR v.state <> 'published' OR t.version IS NULL OR
       NOT EXISTS (SELECT 1 FROM stat_values x WHERE x.version = v.id));
```

В [панели администратора](data-management.md) сравните номера версий, отчёт и историю с состоянием на дату копии. Для известной территории сверьте код, значение, единицы и год в паспорте или на восстановленной карте. Не выполняйте пробный возврат версий на рабочей БД.

## Обновления эксплуатации и DR с версии 3.6.0

- **Пробы здоровья и graceful shutdown:** добавлен облегчённый endpoint `GET /api/health/live` (liveness без обращения к SQLite); в `Dockerfile` параметр `HEALTHCHECK` использует `${PORT:-8000}` и обращается к `/api/health`; в `lifespan()` добавлено закрытие активных комнат и фоновых таймеров `DuelRoom`.
- **Docker Compose (`docker-compose.yml`):** настроены `init: true`, `stop_grace_period: 30s`, ротация журналов `json-file` (`max-size: "10m"`, `max-file: "5"`), а с версии 3.8.0 — `read_only: true`, `tmpfs: /tmp:rw,noexec,nosuid,size=256m`, `security_opt: [no-new-privileges:true]` и `cap_drop: [ALL]`.
- **Кэш сборки `Dockerfile`:** аргументы `VCS_REF`/`BUILD_DATE` перенесены после `COPY requirements.txt` и `RUN pip install`, сократив время пересборки при изменении коммита с `75.35 с` до `2.64 с`.
- **Миграция `v9` (`3.6.0_perf_indexes`):** добавляет индексы `idx_user_sessions_time`, `idx_telemetry_created_type` и `idx_results_leaderboard` в пошаговом транзакционном раннере (`_exec_sql_statements` вместо `executescript()`). Схема совместима по формату таблиц с `v8`.
- **Пошаговая инструкция DR и отката через Portainer / Docker:** подробный регламент, результаты 16-шаговой репетиции (`100%` паритет SHA-256) и порядок отката см. в [disaster-recovery.md](disaster-recovery.md).
- **Ограничение инфраструктуры (`*.r61.net`):** в связи с истечением TLS-сертификата `*.r61.net` `12.12.2026` автоматизированный или удалённый деплой через Portainer приостановлен до обновления сертификата; используйте фиксированный тег `ghcr.io/kazuzjkee/geoatlas:sha-<commit>`.

## Безопасная миграция старых volumes (исправление `exit 77`) через веб-интерфейс Portainer без SSH

С версии `3.8.0` контейнер приложения работает от непривилегированного пользователя `10001:10001` (`geoatlas:geoatlas`) с `read_only: true`, `cap_drop: [ALL]` и `no-new-privileges:true`. Если существующие production volumes (`geoatlas_data` и `geoatlas_backups`) были созданы старой версией от `root` (`0:0`), при старте сработает fail-closed защита (`scripts/entrypoint_check.py`) с ошибкой `exit 77`.

> [!IMPORTANT]
> **Принципы безопасности миграции:**
> - **Не** используйте `chmod 777`, **не** отключайте `entrypoint_check.py`, **не** возвращайте `geoatlas_app` на `root`, **не** включайте `privileged` и **не** пробрасывайте `/var/run/docker.sock`.
> - **Не** создавайте новые пустые volumes вместо существующих: флаг `--require-existing-db` автоматически прервёт работу с кодом `3`, если в `/app/data/geoatlas.db` нет существующей непустой БД.
> - Утилита `scripts/migrate_volume_permissions.py` **сначала проверяет все указанные volumes целиком** (отклоняя симлинки, FIFO, сокеты, устройства и каталоги `/app`), и только затем создаёт резервную копию (`--backup-first`), переводит права на `10001:10001` (`0750`/`0640`) и проверяет запуск от `10001:10001` (`--verify-nonroot`).
> - Миграция выполняется **однократно**; при всех последующих обновлениях GeoAtlas повторять её не нужно.

### Способ А — Одноразовый контейнер в Portainer Web UI (без SSH, рекомендуется)

1. **Проверьте фактические имена volumes:**
   - В Portainer откройте **Volumes** и найдите существующие тома стека GeoAtlas (обычно `<имя_стека>_geoatlas_data` и `<имя_стека>_geoatlas_backups`, либо `geoatlas_data` и `geoatlas_backups`). Запишите их точные имена.
   - Убедитесь в карточке контейнера `geoatlas_app` (раздел **Volumes**), какие именно имена смонтированы в `/app/data` и `/app/backups`.
2. **Остановите все процессы записи:**
   - В **Containers** выберите `geoatlas_app` (и контейнер `backup`, если он запущен) и нажмите **Stop**. Убедитесь, что статус — `stopped` (ни один контейнер не пишет в SQLite).
3. **Шаг 1 — Предварительная проверка (`dry-run`) без изменения прав:**
   - Откройте **Containers → Add container**:
     - **Name:** `geoatlas_volume_migrator`
     - **Image:** `ghcr.io/kazuzjkee/geoatlas:sha-<проверенный-коммит>` (включите **Always pull the image**)
     - **Command & logging → Command (Override):**
       `python /app/scripts/migrate_volume_permissions.py --dry-run --require-existing-db /app/data /app/backups`
     - **Command & logging → User:** `0:0`
     - **Volumes → map additional volume** (выберите **Volume**, НЕ Bind и НЕ создание нового тома!):
       - container `/app/data` → существующий том данных (например, `geoatlas_geoatlas_data`)
       - container `/app/backups` → существующий том бэкапов (например, `geoatlas_geoatlas_backups`)
     - **Network → Network:** `none`
     - **Restart policy:** `Never`
     - **Capabilities:** НЕ включайте `Privileged mode` и НЕ подключайте Docker socket.
   - Нажмите **Deploy the container**, затем откройте **Containers → `geoatlas_volume_migrator` → Logs**.
   - Убедитесь, что в логах есть:
     - `[1/5] Pre-validating 2 volume target(s)...`
     - `[2/5] Checking existing SQLite database... Existing SQLite verified OK (... bytes, PRAGMA integrity_check=ok).`
     - `Validated (dry-run): /app/data (...)` и `/app/backups (...)`
     - `Dry-run complete: zero ownership or permission changes were made.`
   - Если появилась ошибка `MISSING DATABASE ABORT` (код `3`) или `SAFETY ABORT` (код `2`) — **остановитесь**: проверьте точное имя volume в `Portainer → Volumes` или устраните небезопасный объект (симлинк). Удалите контейнер `geoatlas_volume_migrator`.
4. **Шаг 2 — Резервное копирование, перевод прав на `10001:10001` и проверка:**
   - Удалите завершённый контейнер `geoatlas_volume_migrator` (не удаляя volumes!).
   - Снова создайте **Containers → Add container** с теми же параметрами (`Image`, `User: 0:0`, `Network: none`, `Restart policy: Never`, те же два существующих volumes в `/app/data` и `/app/backups`), но укажите **Command (Override)**:
     `python /app/scripts/migrate_volume_permissions.py --require-existing-db --backup-first --verify-nonroot /app/data /app/backups`
   - Нажмите **Deploy the container** и откройте **Logs**. Убедитесь в успешном прохождении всех 5 этапов:
     - `[3/5] ... Pre-migration backup and isolated restore PASSED: /app/backups/pre-nonroot-.../geoatlas-backup-...db` (создана согласованная копия SQLite + `user_maps` и выполнено изолированное пробное восстановление).
     - `[4/5] ... Migrated to 10001:10001 (0750/0640): /app/data` и `/app/backups`.
     - `[5/5] ... Non-root verification PASSED (10001:10001)`.
   - Удалите одноразовый контейнер `geoatlas_volume_migrator` (кнопка **Remove**, **не** отмечая удаление volumes).
5. **Шаг 3 — Запуск основного приложения от `10001:10001`:**
   - В **Stacks → `geoatlas`** убедитесь, что `GEOATLAS_IMAGE_TAG` указывает на проверенный `sha-<коммит>`, сохранены `read_only: true`, `tmpfs`, `cap_drop: [ALL]`, `no-new-privileges:true`, и запустите стек (**Update the stack** или **Start** для `geoatlas_app`).
   - Проверьте **Logs** контейнера `geoatlas_app`, статус `healthy`, `/api/health`, вход в `/admin` → мониторинг и наличие пользователей, результатов, пользовательских карт и статистических наборов.

### Способ Б — Через профиль `COMPOSE_PROFILES=migrate` в Portainer Stack (без SSH)

Если стек развёрнут из актуального `docker-compose.yml` (содержит opt-in сервис `volume_migrator` с `profiles: [migrate]`, `network_mode: none`, `cap_drop: [ALL]` и минимальными `cap_add: [CHOWN, FOWNER, DAC_OVERRIDE, SETUID, SETGID]`):
1. Остановите `geoatlas_app` (и `backup`).
2. В настройках Stack временно добавьте переменные окружения `COMPOSE_PROFILES=migrate` и `GEOATLAS_MIGRATE_ARGS=--dry-run` → **Update the stack** → проверьте логи `volume_migrator`.
3. Измените `GEOATLAS_MIGRATE_ARGS=--backup-first --verify-nonroot` → **Update the stack** → дождитесь `Non-root verification PASSED (10001:10001)` в логах `volume_migrator`.
4. Удалите `COMPOSE_PROFILES=migrate` и `GEOATLAS_MIGRATE_ARGS` из переменных Stack → **Update the stack** (сервис `volume_migrator` больше не запускается, а `geoatlas_app` стартует строго от `10001:10001`).

### Разделение полномочий с администратором инфраструктуры

- **Выполняется владельцем стека в Portainer Web UI:** проверка имён volumes, остановка контейнеров, `dry-run`, резервное копирование в `geoatlas_backups`, миграция прав `0:0 → 10001:10001`, обновление тега образа и приёмка.
- **Требует полномочий администратора инфраструктуры / Docker-хоста:** продление истёкшего (`12.12.2026`) TLS-сертификата домена `*.r61.net`, выгрузка архива `pre-nonroot-*` из volume `geoatlas_backups` за пределы Docker-хоста (внешнее резервное хранилище), настройка правил firewall для порта `8067` и выдача списка доверенных IP для `FORWARDED_ALLOW_IPS`.

## Обновления безопасности контейнера с версии 3.8.0 (Non-Root `10001:10001` и `read_only`)

1. **Непривилегированный пользователь `10001:10001` (`geoatlas`):** контейнер больше не запускается от `root`. Файловая система `/app` доступна только для чтения (`read_only: true`), временные файлы размещаются в `tmpfs` (`/tmp`), все Linux capabilities сброшены (`cap_drop: [ALL]`), включён `no-new-privileges:true`.
2. **Fail-closed защита при старте (`scripts/entrypoint_check.py`):** перед запуском `uvicorn` проверяются права записи в `GEOATLAS_DATA_DIR`, `DUEL_DATA_DIR`, `GEOATLAS_BACKUP_DIR` (если задан) и `/tmp`, а также доступность существующих файлов `geoatlas.db*`. При отсутствии необходимых прав контейнер завершается с кодом **`77`** и отправляет оператора к этой инструкции.
3. **Одноразовая безопасная миграция прав legacy volume (выполняется вручную оператором после резервного копирования):**

```bash
# Используйте переменные, полученные выше из существующего контейнера.
docker volume inspect "${DATA_VOLUME:?}" "${BACKUP_VOLUME:?}" --format '{{.Name}}'
mounts=(--mount "type=volume,source=$DATA_VOLUME,target=/app/data"
        --mount "type=volume,source=$BACKUP_VOLUME,target=/app/backups")
docker run --rm --network none --user 0:0 "${mounts[@]}" "$IMAGE" test -s /app/data/geoatlas.db
docker run --rm --network none --user 0:0 "${mounts[@]}" "$IMAGE" \
  python /app/scripts/migrate_volume_permissions.py --dry-run /app/data /app/backups

# Сверьте перечень и типы файлов. Только после успешной проверки и остановки записи
docker run --rm --network none --user 0:0 "${mounts[@]}" "$IMAGE" \
  python /app/scripts/migrate_volume_permissions.py /app/data /app/backups
docker run --rm --network none --read-only --tmpfs /tmp:rw,nosuid,noexec,size=256m \
  "${mounts[@]}" -e GEOATLAS_BACKUP_DIR=/app/backups "$IMAGE" \
  python /app/scripts/entrypoint_check.py
```

Утилита `scripts/migrate_volume_permissions.py` использует `os.lstat` и `os.walk(..., followlinks=False)`, никогда не изменяет `/app`, не выставляет `0777` и прерывает работу до внесения любых изменений при обнаружении символических ссылок или специальных файлов.
4. **CI/CD и зависимости:** все пакеты в `requirements.txt` закреплены точными версиями (`==`); подробности однократной сборки Docker и проверок Playwright см. в [ci-cd.md](ci-cd.md).
