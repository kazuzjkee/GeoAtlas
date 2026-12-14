# GeoAtlas 3.6.0 — Security Validation & Hardening Report

**Дата аудита и проверки:** 13.12.2026
**Область проверки:** авторизация, сессии, CSRF, CSP, CORS, rate limiting, RBAC, изоляция пользовательских проектов, Map Manager, Data Manager (`statistics_table.py`), импорт/экспорт, WebSocket, журналирование и контейнеризация.
**Ограничение среды:** тестирование проводилось исключительно на изолированном локальном стенде с временными `GEOATLAS_DATA_DIR` и `DUEL_DATA_DIR` без доступа к production и реальным пользовательским ПДн.

В 4.0 транспорт из SEC-05 удалён. Исторический результат ниже относится к предыдущему релизу. Теперь проверяются отказ в соединении со старым адресом и изоляция участников HTTP-комнат.

## 1. Реестр подтверждённых проблем и выполненных исправлений

| ID | Приоритет | Компонент | Подтверждённая проблема | Реализованное исправление |
| --- | --- | --- | --- | --- |
| SEC-01 | **High** | `server.py` (`/admin`) | Сырой `json.dumps(...)` внутри inline `<script>` допускал выход из скрипта при появлении `</script>` в метаданных | Введён `_safe_inline_json()` (экранирование `<`, `>`, `&`, `\u2028`, `\u2029`) и `html.escape()` |
| SEC-02 | **High** | `server.py` (`/api/auth/send-code`) | Отправка кода для несуществующего email создавала пустую учётную запись в обход `GEOATLAS_REGISTRATION_ENABLED=false`, согласий 152-ФЗ и проверки пароля | Строгая проверка `registration_policy()` и существования ожидающей подтверждения записи (`if not existing or existing.get("email_verified")`) с нейтральным ответом `200` без записи в БД |
| SEC-03 | **Medium** | `server.py` (`/admin/export-csv`, `/api/admin/export-moodle`) | Возможная CSV-инъекция формул (`=`, `+`, `-`, `@`) и неэкранированный XML в Moodle-выгрузке | Применены `safe_csv_cell()` и `xml.sax.saxutils.escape()` |
| SEC-04 | **Medium** | `routers/laboratory.py` | Учётка Basic Auth без числового `user["id"]` приводила к HTTP `500` на `/api/laboratory/projects*` | Проверка `_account(user)` возвращает `HTTP 403 Forbidden` |
| SEC-05 | **Medium** | `server.py` (`/ws/duel/{room_id}/{player_id}`) | WebSocket-подключение не проверяло заголовок `Origin` (риск CSWSH) | Добавлена валидация `Origin` по доверенным origin-ам с закрытием `4403` для чужих источников |
| SEC-06 | **Medium** | `server.py`, `routers/education.py` | Неограниченный рост словарей `_rate_limit_store`, `_telemetry_limit_store`, `_invalid_invites` и глобальный lockout по `login:{identifier}` | Ограничение размера (`8192`/`4096`) с LRU/TTL-вытеснением и привязка `login` rate limit к паре `{client_ip}:{identifier}` |
| SEC-07 | **Medium** | `map_manager.py`, `statistics_table.py` | Зависимость от декларируемого `file_size` заголовка ZIP, отсутствие фильтра `</>` в `configure()`, остаток файла при ошибке коммита `publish()` и отсутствие блокировки `activeX`/`externallink` в XLSX | Потоковое чтение с подсчётом фактических распакованных байтов (`MAX_UNPACKED = 200 MiB`, `MAX_XLSX_UNPACKED = 24 MiB`, `MAX_XLSX_PART_BYTES = 512 KiB`), откат файлов при сбое БД в `publish()`, проверка HTML в `configure()`, отклонение `activeX`/`externallink` в XLSX |
| SEC-08 | **Medium** | `server.py` (CORS & OTP SMTP) | Небезопасная дефолтная конфигурация `ALLOWED_ORIGINS="*"` с `allow_credentials=True` и залипание cooldown при отказе SMTP | Явный запрет `allow_credentials=True` при wildcard `ALLOWED_ORIGINS`, откат кода подтверждения при ошибке SMTP (`_rollback_failed_email_code`) |
| SEC-09 | **Low** | `admin.html`, `server.py` | Незафиксированная версия `chart.js` без номера релиза, неполные директивы CSP и утечка `{exc}`/`{map_file}` в 4 сообщениях об ошибках | Версия `chart.js@4.4.3`, добавлены директивы `base-uri 'self'; object-src 'none'; form-action 'self'`, обобщены детали ошибок в ответах клиенту |

## 2. Подтверждённая автоматическая верификация (Python 3.11.18)

- **Аудит безопасности (`tests/test_security_audit.py`, `test_stage1_security.py`, `test_auth.py`, `test_ux_map_upload.py`, `test_statistics.py`, `test_laboratory.py`, `test_education.py`):** пройдено полностью (сводно подтверждено как в целевых запусках `50 passed`, так и в финальном полном прогоне `305 passed, 132 skipped, 0 failed`).
- **Проверенные инварианты:**
  - Запрет обхода регистрации через `/api/auth/send-code`;
  - Отклонение чужого `Origin` (`4403`) на WebSocket-дуэли;
  - Потоковое ограничение распаковки ZIP/XLSX с поддельными заголовками `file_size`;
  - Откат артефактов `map_manager.publish()` при сбое транзакции SQLite;
  - Строгий `403` для Basic Auth на `/api/laboratory/projects*` и `/api/admin/*`;
  - Отсутствие публичного доступа к пользовательским картам, проектам, учебным группам и ПДн; защита экспортов 152-ФЗ заголовками `Cache-Control: no-store`.

## 3. Остаточные операционные рекомендации (вне 3.6.0-патча)

1. В следующем инфраструктурном цикле рассмотреть перевод процесса внутри Docker-контейнера на непривилегированного пользователя (`USER appuser`) с проверкой прав на существующий volume `geoatlas_data` (в `3.6.0` `root` сохранён для 100% совместимости со смонтированным production volume).
2. После согласования с юридической службой ЮФУ перевести юридические документы из черновиков в статус `approved` согласно [legal/university-approval.md](legal/university-approval.md).
3. Поддерживать регулярный аудит зависимостей (`requirements.txt` с точными версиями в образах CI/GHCR) и не отключать CSRF/HTTPS proxy-заголовки на продакшн-узле.
