# Решение о готовности к релизу GeoAtlas 3.0 RC

## 1. Матрица готовности компонентов

| Компонент | Состояние | Доказательства проверки | Ограничения | Блокирует ли production-релиз |
| --- | --- | --- | --- | --- |
| Главная страница и навигация (`/`) | **Готов** | `tests/test_landing_browser.py` (`8/8 passed`), `test_release_rc_browser.py` (`rc_home_1366.png`), удалены неточные ссылки на GADM | Калькулятор носит учебный характер; desktop-слайд-шоу отключается на mobile/`prefers-reduced-motion` | **Нет** |
| Региональные карты, практикум, словарь, дуэли | **Готов** | `pytest` (`test_education.py`, `test_dictionary.py`, `test_duel.py`), `test_release_rc_browser.py` (`/map/rostov`, `/map/krasnodar`, `/practicum`) | Карта РФ и экспериментальные пилоты заблокированы (`503`) | **Нет** |
| Авторизация, сессии и роли (`auth_service.py`) | **Готов** | `test_auth.py` (10 passed), CSRF, rate-limit, scrypt, OIDC RS256, `FORWARDED_ALLOW_IPS` в `Dockerfile` | При проксировании в ЮФУ оператор должен подтвердить список доверенных IP и изоляцию порта `8067` | **Условно** (требует подтверждения firewall/IP админом) |
| Аналитика, паспорта 99 МО, Time Atlas, Map Studio | **Готов** | `test_analytics.py`, `test_timeline.py`, `test_studio_api.py`, `test_release_rc_browser.py`, `check_geodata_quality.py` | 1 пропуск `preschool_places` 2025 РО; 2008–2009 РО `population_avg` исключены как NoData | **Нет** |
| 3D-карты, рельеф DEM и горизонтали (`/maps3d`) | **Готов** | `test_maps3d.py`, `test_terrain_metrics.py`, `test_contours.py`, удалённый `docker_smoke.py --require-terrain` | Copernicus GLO-30 — DSM, не DTM | **Нет** |
| Спутниковый анализ Sentinel-2 (`/remote-sensing`) | **Готов** | `test_sentinel_core.py`, `test_remote_sensing.py`, удалённый `docker_smoke.py --require-sentinel` | Два пилотных участка по 104,86 км² за 3 даты 2025 г. | **Нет** |
| Пространственная лаборатория (`/laboratory`) | **Готов** | `test_laboratory.py`, `test_release_rc.py` (`rc_laboratory_1366.png`), ускорение `analyze` на 43,2 % в блоке 2 | Производительность одного воркера ~165 rps при 25–50 VU (GIL) | **Нет** |
| Гидрология HydroSHEDS (`/hydrology`) | **Опционально** | `test_hydrology.py`, `rc_hydrology_1366.png` (корректный fallback при отсутствии ресурса) | Исключён из Git/GHCR по HydroSHEDS v1 License Agreement; подключается только оператором локально | **Нет** (при наличии безопасного fallback) |
| Учебные атласы и Education (`/atlases`, `/education`) | **Готов** | `test_atlases.py`, `test_atlases_browser.py`, `test_education_232.py`, `rc_atlases_1366.png`, WAL-чтение | Оценка открытых работ — ручная; статический PDF не заменяет ГИС | **Нет** |
| Панель Admin 2.0 (`/admin`) и загрузка ZIP | **Готов** | `test_admin.py`, `test_release_rc.py` (413 на >50 МБ, 400 на >200 файлов), `rc_admin_1366.png` | Внешнее расписание cron для резервного копирования на хосте не проверяется из контейнера | **Нет** |
| База данных и миграции `v1–v6` (`db.py`) | **Готов** | `test_release_rc.py`, `test_legal_compliance.py` (идемпотентность, сохранение пользователей/результатов/проектов/групп/атласов, Backup API + restore) | Обновление production требует обязательной копии `geoatlas_data` до редеплоя | **Нет** |
| Правовое соответствие РФ (152-ФЗ / 149-ФЗ / 273-ФЗ / лицензии) | **Технически реализовано, ожидает утверждения оператором** | `test_legal_compliance.py`, `test_legal_browser.py`, `/legal`, `/account/privacy`, вкладка `/admin` «ПДн и жалобы», контроль сроков, `public_launch_readiness()` в `/api/admin/system-health` | Правовые документы в статусе `draft` без реквизитов ЮФУ (`public_launch_ready=false`); архивные файлы GADM 4.1 остаются в Git; HydroSHEDS отключён | **Да (открытая регистрация реальных пользователей допустима только после утверждения документов и заполнения реквизитов; до этого допустим лишь изолированный стенд с синтетическими аккаунтами или `GEOATLAS_REGISTRATION_ENABLED=false`)** |

---

## 2. Итоговый вердикт: **NO-GO для публичного production-запуска до юридического утверждения оператором (технически GO для закрытого университетского тестирования / RC2 с синтетическими аккаунтами)**

Технических дефектов стабильности, миграций БД или безопасности в публичной поставке **не выявлено**: все защитные механизмы 152-ФЗ/149-ФЗ/273-ФЗ реализованы и проверены автотестами и браузером. Однако **публичный промышленный запуск с реальными персональными данными заблокирован организационно-правовыми условиями** (см. [`docs/legal/university-approval.md`](../legal/university-approval.md) и [`docs/legal/release-checklist.md`](../legal/release-checklist.md)):

1. **Утверждение документов и реквизитов оператора (`public_launch_ready=true`):** техническая доступность формы регистрации управляется независимо через `GEOATLAS_REGISTRATION_ENABLED`, однако до получения согласования ЮФУ и установки `GEOATLAS_LEGAL_STATUS=approved`, `GEOATLAS_OPERATOR_NAME`, `GEOATLAS_OPERATOR_CONTACT_EMAIL`, `GEOATLAS_OPERATOR_ADDRESS` правовые документы остаются в статусе `ЧЕРНОВИК` (`public_launch_ready=false`). Открытая регистрация реальных пользователей недопустима до выполнения этого условия; на публичном сервере при несогласованных документах необходимо выключать регистрацию (`GEOATLAS_REGISTRATION_ENABLED=false`) либо работать только на изолированных стендах с синтетическими аккаунтами.
2. **Уведомление РКН, УЗ ИСПДн и локализация в РФ:** требуются письменное подтверждение охвата уведомлением РКН, определение УЗ (ПП РФ № 1119 / Приказ ФСТЭК № 117) и локализации Docker-хоста + `SMTP_HOST` на территории РФ.
3. **Лицензии геоданных:** `GEOATLAS_HYDROLOGY_ENABLED=0` остаётся выключенным до согласования HydroSHEDS EULA; архивные файлы `Py_Geo/shape/russia/gadm41_RUS_1.*` подлежат плановому удалению владельцем ([`docs/legal/geodata-licenses.md`](../legal/geodata-licenses.md)).

### Обязательные действия администратора инфраструктуры и владельца

1. **Перед обновлением в Portainer:** выполнить согласованную копию рабочей БД (`docker exec geoatlas_app python /app/scripts/backup_sqlite.py --retention-days 30`) и выгрузить `.db`, `.json` и `.sha256` во внешнее хранилище. Сохранить volume `geoatlas_data`.
2. **Сеть и Reverse Proxy:** подтвердить изоляцию прямого порта `8067` от внешней сети и при необходимости задать точные IP/подсети прокси в переменной `FORWARDED_ALLOW_IPS`.
3. **Фиксация образа:** использовать в Portainer конкретный проверенный тег `GEOATLAS_IMAGE_TAG=sha-<хэш>` (или `@sha256:...`) вместо изменяемого тега `main`.
4. **Согласование и активация 152-ФЗ:** пройти чеклист [`docs/legal/university-approval.md`](../legal/university-approval.md) и перевести `.env` в статус `GEOATLAS_LEGAL_STATUS=approved`.
5. **Очистка архивных шейп-файлов GADM:** по отдельному решению владельца удалить `Py_Geo/shape/russia/gadm41_RUS_1.*` (новым коммитом и при необходимости отдельной очисткой истории).
6. **Финальный тег релиза `3.0.0`:** создаётся вручную владельцем проекта только после закрытия правовых блокеров.

---

## 3. Обновление готовности к релизу GeoAtlas 3.6.0 (13.12.2026)

- В релизе `GeoAtlas 3.6.0` выполнена комплексная стабилизация производительности, безопасности, миграций `v1–v9`, контейнеризации и аварийного восстановления; актуальный сводный отчёт вынесен в [`docs/production-readiness.md`](../production-readiness.md).
- **Статус технических проверок `3.6.0`:** `pytest` (Python `3.11.18`) `305 passed, 132 skipped, 2 warnings` (`0 failed`), `24 passed` Playwright E2E на изолированном стенде, живая визуальная приёмка `/browser`, `scripts/check_geodata_quality.py` (`8 pass, 1 warn, 0 fail`), `scripts/docker_smoke.py --require-terrain --require-sentinel` **PASSED** и 16-шаговая DR-репетиция с `100%` паритетом SHA-256.
- **Сохраняющиеся внешние блокеры публичного запуска:** отсутствие утверждения юридических документов оператором ЮФУ (`public_launch_ready=false`), истёкший TLS-сертификат на домене инфраструктуры `*.r61.net` (до продления — только локальный/ручной контроль обновления образа по [`docs/disaster-recovery.md`](../disaster-recovery.md)) и лицензионное отключение HydroSHEDS (`GEOATLAS_HYDROLOGY_ENABLED=0`). Вердикт: **условно готово к контролируемой учебной эксплуатации (Conditional GO) / NO-GO для неограниченного публичного открытия без закрытия правовых и TLS-блокеров**.
