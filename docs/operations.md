# Эксплуатация GeoAtlas

## Команды перед обновлением в Portainer

Команды ниже выполняет оператор на Docker-хосте с доступом к Portainer. Подставьте **проверенный digest** образа из успешного Docker smoke того же коммита. Скрипт резервирования есть в новом образе и может запускаться как одноразовый helper против работающей SQLite без запуска FastAPI или миграций. Фактическое имя volume берётся из контейнера, а не угадывается по имени Stack:

```bash
IMAGE='ghcr.io/kazuzjkee/geoatlas@sha256:<проверенный-digest>'
DATA_VOLUME=$(docker inspect geoatlas_app --format '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Name}}{{end}}{{end}}')
test -n "$DATA_VOLUME" || { echo 'Не найден volume /app/data'; exit 1; }
docker run --rm --mount "type=volume,source=$DATA_VOLUME,target=/app/data" "$IMAGE" \
  python /app/scripts/backup_sqlite.py --retention-days 30
```

Успешное завершение означает, что SQLite Backup API создал согласованную копию с учётом WAL, `integrity_check` прошёл, а восстановление в отдельную временную БД было проверено. Из защищённого каталога на хосте (не из web root) выгрузите последнюю копию и её подтверждение:

```bash
umask 077
mkdir -p /secure/geoatlas-backups
cd /secure/geoatlas-backups
BACKUP_FILE=$(docker run --rm --mount "type=volume,source=$DATA_VOLUME,target=/app/data" "$IMAGE" \
  python -c "from pathlib import Path; p=Path('/app/data/backups'); print(max(p.glob('geoatlas-backup-*.db'), key=lambda f:f.stat().st_mtime).name)")
docker cp "geoatlas_app:/app/data/backups/$BACKUP_FILE" "./$BACKUP_FILE"
docker cp "geoatlas_app:/app/data/backups/${BACKUP_FILE%.db}.json" "./${BACKUP_FILE%.db}.json"
sha256sum "$BACKUP_FILE" > "${BACKUP_FILE}.sha256"
```

Перед запуском миграций проверьте восстановление **только на новом временном volume**. Следующий блок использует экспортированный файл из текущего каталога, не подключает рабочий volume и не публикует порт:

```bash
RESTORE_VOLUME="geoatlas_restore_$(date +%Y%m%d%H%M%S)"
docker volume create "$RESTORE_VOLUME"
docker run --rm -i \
  --mount "type=volume,source=$RESTORE_VOLUME,target=/app/data" \
  --mount "type=bind,source=$PWD/$BACKUP_FILE,target=/restore/source.db,readonly" \
  "$IMAGE" python - <<'PY'
import asyncio
from pathlib import Path
import sqlite3
import backup_service

source = Path('/restore/source.db')
assert backup_service.verify_integrity(source)
assert backup_service.verify_restore(source)
original = sqlite3.connect(f'{source.resolve().as_uri()}?mode=ro&immutable=1', uri=True)
restored = sqlite3.connect('/app/data/geoatlas.db')
original_count = original.execute('SELECT COUNT(*) FROM results').fetchone()[0]
original.backup(restored)
restored.close()
original.close()

import server
async def start_once():
    async with server.lifespan(server.app):
        pass
asyncio.run(start_once())
asyncio.run(start_once())  # повтор миграций должен быть безопасен

check = sqlite3.connect('/app/data/geoatlas.db')
assert check.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
assert check.execute('SELECT COUNT(*) FROM results').fetchone()[0] >= original_count
check.close()
print('Восстановление и повторные миграции: OK')
PY
```

После проверки сохраните временный volume до завершения релиза для разбора, затем удалите его отдельно по согласованному регламенту. Рабочий `geoatlas_data` не удаляйте. Проверка не подменяет репетицию legacy-импорта, если на действующем хосте есть отдельные legacy JSON: их наличие и перенос в тестовый набор нужно согласовать до обновления.

## Проверка сетевого доступа и proxy headers

`docker-compose.yml` публикует `8067:8000` без привязки к loopback, а Docker CMD запускает Uvicorn с `--forwarded-allow-ips='*'`. До обновления оператор должен подтвердить фактическую изоляцию порта правилами хоста/сети ЮФУ и список доверенных IP reverse proxy. Не подставляйте вымышленные адреса.

## Чек-лист перед развёртыванием GeoAtlas 3.0 (миграция v4 → v5 и HydroSHEDS)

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

Рабочая БД находится в Docker volume `geoatlas_data` по пути `/app/data/geoatlas.db`. При работающем контейнере запустите:

```bash
docker exec geoatlas_app python /app/scripts/backup_sqlite.py --retention-days 30
```

Утилита использует SQLite Backup API для согласованного снимка БД в режиме WAL, затем выполняет `PRAGMA integrity_check` и пробное восстановление в отдельную временную БД. Копии и результаты проверки хранятся в `/app/data/backups`; файлы старше заданного срока удаляются **только** если они созданы этой утилитой и имеют её служебный файл. Существующие копии других механизмов не затрагиваются. Для другого каталога задайте `GEOATLAS_BACKUP_DIR` вне `/app/public` и в доступном контейнеру хранилище. Срок хранения можно задать аргументом `--retention-days` или переменной `GEOATLAS_BACKUP_RETENTION_DAYS` (1–3650 дней). Стандартное значение — 30 дней.

Настройте на хосте ежедневный планировщик, например cron в 03:00: `0 3 * * * docker exec geoatlas_app python /app/scripts/backup_sqlite.py --retention-days 30`. Проверяйте код завершения и журнал задания. Скрипт не настраивает расписание сам. Регулярно вывозите проверенные файлы из volume на отдельное защищённое хранилище, например через `docker cp geoatlas_app:/app/data/backups/… <защищённый каталог>`; хранение только в том же volume не защищает от потери хоста. Права на копии должны ограничивать доступ к пользовательским данным. Админ-панель показывает локальные проверки, но не подтверждает наличие работающего внешнего планировщика или копии вне хоста.

Перед обновлением создайте отдельную проверенную копию и сохраните её вне volume. На временной копии рабочего набора проверьте запуск нового образа и миграции; не используйте production-БД для репетиции. `db.init_db()` выполняет совместимые повторяемые миграции при запуске. Сверьте число ожидаемых таблиц, статус SQLite в панели и логи миграции.

## Обновление и восстановление

1. Проверьте успешные CI, Docker smoke и опубликованный SHA/digest образа. Сохраните текущий digest и проверенную копию БД. В Portainer Stack проверьте наличие обязательных переменных по `.env.example` без вывода секретов. Обновляйте образ через Pull and redeploy, сохраняя `geoatlas_data`; не выбирайте удаление volume.
2. Откройте логи контейнера в Portainer или выполните `docker logs geoatlas_app --tail 200`. При сбое запуска проверьте полный traceback. Healthcheck контейнера запрашивает `/api/health`, который проверяет доступность БД и базовой схемы. В админ-панели проверьте SQLite, георесурсы, WorldCover и дату последней копии.
3. Проверьте главную страницу, вход и выход, региональные карты с реками и водоёмами, обе версии WorldCover, сохранение учебного результата и доступ только администратора к техническому мониторингу. Карта России пока отключена. Проверку SMTP проведите тестовым письмом для регистрации или восстановления пароля.
4. При сбое сначала сохраните текущий volume и логи для разбора. Остановите приложение до замены БД. Восстановление делайте из проверенной копии в **новый временный volume/каталог**, проверяя `PRAGMA integrity_check` и запуск нужного образа. После подтверждения выполните перенос по согласованному плану обслуживания. Не подменяйте файл `geoatlas.db` в работающем контейнере: рядом может существовать WAL. Не удаляйте прежнюю БД и копии до завершения проверки.
5. Для отката образа выберите сохранённый digest, а не подвижный тег `main`. Старый код может не понимать новую схему: сначала проверьте совместимость на копии. При несовместимости восстановите соответствующую версию БД в отдельном volume и согласуйте потерю записей, созданных после копии. Автоматического отката и production deployment нет.

SMTP настраивается переменными `MAIL_PROVIDER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `SMTP_USE_TLS`; значения держите только в защищённых настройках Portainer. Проверяйте доставку и логи без публикации кода письма и адресов пользователей. Отдельно согласуйте с владельцем расписание, внешний носитель, срок хранения, RPO/RTO, доступ к Portainer/GHCR и лицензии геоданных; это нельзя подтвердить из репозитория.
