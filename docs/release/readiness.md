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
| База данных и миграции `v1–v5` (`db.py`) | **Готов** | `test_release_rc.py` (идемпотентность, сохранение пользователей/результатов/проектов/групп/атласов, Backup API + restore) | Обновление production требует обязательной копии `geoatlas_data` до редеплоя | **Нет** |

---

## 2. Итоговый вердикт: **GO (для университетского развёртывания с обязательным соблюдением регламента оператора)**

Критичных блокирующих дефектов безопасности, миграций БД или лицензирования в публичной поставке **нет**. Все подтверждённые замечания этапа RC устранены и проверены автотестами, нагрузочным стендом и реальным браузером.

### Действия, требующие участия владельца проекта или администратора инфраструктуры ЮФУ

1. **Перед обновлением в Portainer:** выполнить согласованную копию рабочей БД (`docker exec geoatlas_app python /app/scripts/backup_sqlite.py --retention-days 30`) и выгрузить `.db`, `.json` и `.sha256` во внешнее хранилище. Сохранить volume `geoatlas_data`.
2. **Сеть и Reverse Proxy:** подтвердить изоляцию прямого порта `8067` от внешней сети и при необходимости задать точные IP/подсети прокси в переменной `FORWARDED_ALLOW_IPS`.
3. **Фиксация образа:** использовать в Portainer конкретный проверенный тег `GEOATLAS_IMAGE_TAG=sha-<хэш>` (или `@sha256:...`) вместо изменяемого тега `main`.
4. **HydroSHEDS v1 (опционально):** при желании активировать `/hydrology` на сервере ЮФУ получить правовое подтверждение условий передачи HydroSHEDS EULA и смонтировать том `/app/geodata/hydrology:ro` + `GEOATLAS_HYDROLOGY_ENABLED=1`.
5. **Очистка архивных шейп-файлов GADM (по решению владельца):** хотя карта России заблокирована (`503`) и не попадает в Docker-образ, архивные файлы `Py_Geo/shape/russia/gadm41_RUS_1.*` остаются в истории/репозитории Git и при желании могут быть вынесены из репозитория в рамках отдельного решения.
6. **Финальный тег релиза `3.0.0`:** создаётся вручную владельцем проекта после проверки развёртывания RC.
