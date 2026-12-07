# Развёртывание и восстановление GeoAtlas 3.0 RC (Portainer)

Руководство дополняет [../operations.md](../operations.md) готовой конфигурацией для безопасного обновления production через Portainer. **Все действия на production-сервере выполняются вручную администратором инфраструктуры ЮФУ.**

## 1. Целевая конфигурация Compose / Portainer

Используйте актуальный [docker-compose.yml](../../docker-compose.yml) с обязательной фиксацией проверенного тега `sha-<коммит>` для финального развёртывания:

```yaml
name: geoatlas

services:
  geoatlas:
    image: ghcr.io/kazuzjkee/geoatlas:${GEOATLAS_IMAGE_TAG:-main} # для релиза указать sha-<commit>
    pull_policy: always
    container_name: geoatlas_app
    ports:
      - "8067:8000"
    environment:
      - PORT=8000
      - ENVIRONMENT=production
      - CARTO_KEY=${CARTO_KEY}
      - GEOATLAS_DATA_DIR=/app/data
      - DUEL_DATA_DIR=/app/data
      - MAIL_PROVIDER=${MAIL_PROVIDER:-smtp}
      - SMTP_HOST=${SMTP_HOST:-}
      - SMTP_PORT=${SMTP_PORT:-465}
      - SMTP_USERNAME=${SMTP_USERNAME:-}
      - SMTP_PASSWORD=${SMTP_PASSWORD:-}
      - SMTP_FROM_EMAIL=${SMTP_FROM_EMAIL:-}
      - SMTP_FROM_NAME=${SMTP_FROM_NAME:-GeoAtlas ЮФУ}
      - SMTP_USE_TLS=${SMTP_USE_TLS:-true}
      - ALLOWED_ORIGINS=${ALLOWED_ORIGINS:-https://geoatlas.sfedu.ru}
      - CSRF_TRUSTED_ORIGINS=${CSRF_TRUSTED_ORIGINS:-https://geoatlas.sfedu.ru}
      - FORWARDED_ALLOW_IPS=${FORWARDED_ALLOW_IPS:-127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16}
      - ADMIN_BOOTSTRAP_USERNAME=${ADMIN_BOOTSTRAP_USERNAME:-}
      - ADMIN_BOOTSTRAP_PASSWORD=${ADMIN_BOOTSTRAP_PASSWORD:-}
    volumes:
      - geoatlas_data:/app/data
      # Опционально ТОЛЬКО при наличии правового основания на HydroSHEDS v1:
      # - /opt/geoatlas/hydrology:/app/geodata/hydrology:ro
    restart: unless-stopped

volumes:
  geoatlas_data:
```

> [!CAUTION]
> **Запрещено** удалять или пересоздавать Docker volume `geoatlas_data` (`docker compose down -v` категорически недопустим). Внутри `/app/data/geoatlas.db` хранятся учётные записи, результаты тестов, учебные группы, отправленные работы и авторские атласы.

## 2. Пошаговое обновление в Portainer

1. **Проверить CI и Docker smoke**: убедитесь, что оба workflow целевого коммита (`CI` и `Build and Publish Docker Image`) завершились со статусом `success`, и запишите точный `sha-<коммит>` (или `@sha256:...`).
2. **Создать согласованную резервную копию БД до обновления**:
   ```bash
   docker exec geoatlas_app python /app/scripts/backup_sqlite.py --retention-days 30
   ```
   Выгрузите последний `.db`, `.json` и вычислите `sha256sum` во внешнее защищённое хранилище на хосте (см. команды в [../operations.md](../operations.md)).
3. **Зафиксировать текущую версию для отката**: запишите текущий digest работающего контейнера `geoatlas_app`.
4. **Обновить Stack в Portainer**:
   - Установите `GEOATLAS_IMAGE_TAG=sha-<новый-коммит>`.
   - При наличии известного IP reverse proxy ЮФУ уточните `FORWARDED_ALLOW_IPS`.
   - Выполните **Update the stack** (с включённым **Re-pull image** и **выключенным** удалением томов).
5. **Проверить healthcheck и ключевые маршруты**:
   - Встроенный `HEALTHCHECK` обращается к `http://127.0.0.1:8000/api/health` (`start-period=45s`).
   - Проверьте `/api/health`, `/atlases`, `/api/atlases` (два демо-атласа), вход в `/education`, пользовательские карты из `/app/data/user_maps` (`/api/user-maps`) и блок состояния в `/admin` (версия схемы `v7`, сохранность старых пользователей и проектов).
   - Убедитесь снаружи proxy, что порт `8067` закрыт firewall для прямого обхода reverse proxy.

## 2.1. Управление регистрацией и условия допуска реальных пользователей

Техническая доступность регистрации (`GEOATLAS_REGISTRATION_ENABLED`) полностью отделена от статуса юридической готовности (`public_launch_ready` / `GEOATLAS_LEGAL_STATUS`):

- `GEOATLAS_REGISTRATION_ENABLED=true` — основная техническая настройка доступности формы и API регистрации (при `false` регистрация отключена и возвращает `HTTP 503`, независимо от статуса документов). Заполнение реквизитов оператора не требуется исключительно для технической активации регистрации.
- `GEOATLAS_LEGAL_STATUS=draft|approved` — юридический статус правовых документов `/privacy`, `/terms`, `/consent` (никогда не утверждается автоматически).
- `GEOATLAS_OPERATOR_NAME`, `GEOATLAS_OPERATOR_CONTACT_EMAIL`, `GEOATLAS_OPERATOR_ADDRESS`, `GEOATLAS_LEGAL_APPROVED_BY` — официальные реквизиты оператора и акт утверждения (обязательны `NAME` и `CONTACT_EMAIL` для перехода `public_launch_ready=true`).
- `GEOATLAS_PD_LEGAL_BASIS=consent` (по умолчанию; допустимы `consent`, `contract`, `law`) — определяет обязательность отдельного чекбокса согласия на обработку ПДн (ст. 9 152-ФЗ).
- Параметры почтового сервера (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`) — для отправки 6-значных кодов подтверждения на любые корректные email-адреса.

**Условия, при которых допустима открытая регистрация реальных пользователей на публичном сервере (`public_launch_ready=true`):**
1. Утверждены и согласованы документы `/privacy`, `/terms`, `/consent`, `/cookies`, `/licenses` с уполномоченными подразделениями оператора (`GEOATLAS_LEGAL_STATUS=approved`).
2. Заполнены достоверные официальные реквизиты оператора (`GEOATLAS_OPERATOR_NAME`, `GEOATLAS_OPERATOR_CONTACT_EMAIL`, рекомендуется `GEOATLAS_OPERATOR_ADDRESS` и `GEOATLAS_LEGAL_APPROVED_BY`) и выбрано правовое основание `GEOATLAS_PD_LEGAL_BASIS`.
3. Настроены реальный SMTP (`MAIL_PROVIDER=smtp`, локализация в РФ), HTTPS/HSTS и согласованное резервное копирование SQLite.

Пока документы находятся в статусе `draft`, публичная открытая регистрация реальных пользователей **юридически не готова** (`public_launch_ready=false`), и допускается только изолированное тестирование с синтетическими учётными записями (или `GEOATLAS_REGISTRATION_ENABLED=false` для закрытия регистрации).

## 3. Подключение модуля гидрологии (опционально)

Ресурс `hydro_local_v1.json.gz` (2 133 274 байт) не входит в образ GHCR из-за требований **HydroSHEDS v1 License Agreement**. При согласовании условий использования администратором/правообладателем:
1. Разместите проверенный архив на хосте, например `/opt/geoatlas/hydrology/hydro_local_v1.json.gz`.
2. Смонтируйте каталог в read-only режиме по пути `/app/geodata/hydrology` (не перекрывая `/app/data`).
3. Добавьте переменные окружения `GEOATLAS_HYDROLOGY_ENABLED=1` и `GEOATLAS_HYDROLOGY_DIR=/app/geodata/hydrology`.

## 4. Процедура отката приложения и восстановления БД

### Откат совместимого кода (без разрушения схемы)
Если возник сбой в прикладном коде после успешного запуска миграций `v1–v5`, верните `GEOATLAS_IMAGE_TAG` в Portainer на сохранённый digest предыдущего образа и предварительно убедитесь на тестовой копии БД, что прежний код корректно читает таблицы с добавленными столбцами/таблицами.

### Полный откат при несовместимости миграции
1. **Остановите** контейнер `geoatlas_app` в Portainer (не трогая volume `geoatlas_data`).
2. Создайте новый временный volume (например `geoatlas_restore_tmp`), скопируйте туда внешнюю резервную копию и проверьте целостность до запуска сервера:
   ```bash
   python - <<'PY'
   import sqlite3
   src = sqlite3.connect("file:/restore/geoatlas-backup.db?mode=ro&immutable=1", uri=True)
   dst = sqlite3.connect("/app/data/geoatlas.db")
   src.backup(dst)
   dst.close(); src.close()
   PY
   ```
3. Проверьте `PRAGMA integrity_check == ok` и тестовый старт старого образа на этом временном volume.
4. Только после подтверждения переключите Compose/Portainer на восстановленный volume или замените БД в остановленном контейнере (удалив старые файлы `-wal` и `-shm` остановленного контейнера после сохранения архива текущего тома для разбора инцидента). Согласуйте с руководством окно потери записей, сделанных после резервной копии.
