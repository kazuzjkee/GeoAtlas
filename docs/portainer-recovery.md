# Восстановление GeoAtlas при exit 77 без SSH

Для Portainer на Docker Standalone. Если TLS не подтверждён, тома недоступны для просмотра или есть другие пишущие узлы, остановитесь и обратитесь к администратору инфраструктуры.

1. В Containers откройте Inspect приложения и перепишите **Name** для каждого из двух Mounts по Destination `/app/data` и `/app/backups`. Проверьте прежний образ и наличие внешней копии. Этот рецепт рассчитан на два разных именованных тома, не bind mounts.
2. Объявите окно обслуживания. Остановите штатный стек, планировщик и все остальные контейнеры с этими томами. В Volumes проверьте, что нет работающих потребителей. Не удаляйте стек и тома. Обычный Update stack сохраняет старого владельца 0:0. Профиль migrate опционален, по умолчанию выполняет только проверку и не блокирует параллельный запуск приложения.
3. В Stacks → Add stack → Web editor создайте отдельный стек `geoatlas-permissions-once`. Вставьте конфигурацию ниже. Замените два имени точными именами существующих томов. Флаг external запрещает создание подменных пустых томов. Используется образ 3.9.0 с проверками миграции.

```yaml
services:
  migrate:
    image: ghcr.io/kazuzjkee/geoatlas:sha-76cfd0a
    user: "0:0"
    network_mode: none
    restart: "no"
    read_only: true
    tmpfs: ["/tmp:rw,noexec,nosuid,size=256m"]
    cap_drop: [ALL]
    cap_add: [CHOWN, FOWNER, DAC_OVERRIDE, SETUID, SETGID]
    healthcheck:
      disable: true
    volumes:
      - existing_data:/app/data
      - existing_backups:/app/backups
    environment:
      GEOATLAS_DATA_DIR: /app/data
      GEOATLAS_BACKUP_DIR: /app/backups
    command: ["python", "/app/scripts/migrate_volume_permissions.py", "--require-existing-db", "--dry-run", "/app/data", "/app/backups"]
volumes:
  existing_data:
    external: true
    name: REPLACE_DATA_VOLUME
  existing_backups:
    external: true
    name: REPLACE_BACKUP_VOLUME
```

4. Deploy the stack. Проверьте в Logs наличие `integrity_check=ok`, обоих путей и `Dry-run complete`, в Inspect статус Exited (0). Повторно проверьте отсутствие работающих писателей. В Editor этого же временного стека замените только `"--dry-run"` на `"--backup-first", "--verify-nonroot"` и нажмите Update the stack. Дождитесь **Exited (0)**, подтверждения копирования и восстановления в `pre-nonroot-*` и проверки от 10001:10001. При любой ошибке оставьте приложение остановленным. Повторный запуск проверяет уже исправленные права и создаёт ещё одну копию. Сохраните логи и выгрузите комплект на защищённое внешнее хранилище.
5. Только после завершения мигратора запустите прежний стек с теми же томами и проверенным SHA-тегом. Оставьте профиль migrate выключенным. Сверьте healthcheck, `/api/health`, версию, вход, пользователей, учебные результаты, карты, статистику и резервирование. Возобновите запись после сверки. При расхождениях следуйте [инструкции восстановления](operations.md). Не откатывайте права на root.

Мигратор исправляет права. Блокировку записи обеспечивает остановка всех потребителей на время работ. Состояние реального сервера подтверждает оператор.
