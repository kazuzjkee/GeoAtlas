# Архитектура GeoAtlas 3.0 RC

GeoAtlas — веб-ГИС и образовательный программно-методический комплекс Южного федерального университета (ИНоЗ ЮФУ), построенный на **FastAPI** (Python 3.11), **SQLite (WAL)** и модульном фронтенде на **HTML/CSS/JS** с использованием **Folium/Leaflet**, **MapLibre GL JS** и **Chart.js**.

## 1. Общая схема архитектуры

```mermaid
flowchart TD
    Client["Браузер пользователя (Light / Dark, 320–2560 px, sw.js v10)"]
    Proxy["Reverse Proxy / HTTPS (FORWARDED_ALLOW_IPS)"]
    App["FastAPI server.py (3.0.0-rc1)"]

    subgraph Routers["Модульные роутеры и подсистемы"]
        Core["Карты, Практикум, Словарь, Дуэли (HTTP + WebSocket), Admin 2.0"]
        Analytics["Аналитика МО, 3D / Морфометрия / Горизонтали (terrain.py)"]
        Lab["Лаборатория (/laboratory, lab_engine.py)"]
        Timeline["Атлас во времени (/timeline, timeline_core.py)"]
        Studio["Конструктор карт (/studio, studio_core.py)"]
        Sentinel["Sentinel-2 L2A ДЗЗ (/remote-sensing, sentinel_runtime.py)"]
        Hydro["Гидрология (/hydrology, hydrology_runtime.py)"]
        Edu["Education (/education, education_store.py)"]
        Atlases["Учебные атласы (/atlases, atlas_store.py)"]
        Meth["Методология и реестр (/methodology)"]
    end

    subgraph Storage["Хранилище и георесурсы"]
        SQLite["SQLite WAL (/app/data/geoatlas.db, v1–v5)"]
        Maps["public/maps/* (OSM границы, паспорта, WorldCover, карты)"]
        Releases["geodata/terrain/*.mbtiles, geodata/sentinel/*.npz"]
        HydroOpt["Опционально: /app/geodata/hydrology/hydro_local_v1.json.gz"]
    end

    Client --> Proxy --> App
    App --> Routers
    Routers --> SQLite
    Routers --> Maps
    Routers --> Releases
    Hydro -. "GEOATLAS_HYDROLOGY_ENABLED=1" .-> HydroOpt
```

## 2. Серверный слой (`server.py`, `routers/`, `*_core.py`)

| Компонент | Файлы | Назначение |
| --- | --- | --- |
| Ядро HTTP/WS | `server.py`, `auth_service.py` | Жизненный цикл `lifespan`, CSRF-фильтр (`csrf_guard`), защита статики/флагов (`auth_and_feature_static_guard`), CSP и заголовки безопасности (`security_headers`), аутентификация (scrypt, сессии, OIDC, SMTP), прокси тайлов, дуэли 1v1, загрузка ZIP (≤ 50 МБ, защита от Zip Slip и zip-bomb) |
| Хранилище | `db.py`, `backup_service.py` | SQLite в режиме WAL (`schema_migrations` v1–v5), согласованное копирование Backup API (`create_backup`, `verify_restore`) |
| 3D и морфометрия | `terrain.py`, `terrain_metrics.py`, `terrain_contours.py` | Отдача Terrarium DEM, морфометрических тайлов, MVT v2.1 горизонталей и высотных профилей |
| Лаборатория | `lab_engine.py`, `routers/laboratory.py` | Буферы AEQD, зональный анализ DEM/WorldCover, сравнение 2–5 МО, кэш муниципальных полигонов и центров |
| Атлас во времени и Studio | `timeline_core.py`, `routers/timeline.py`, `studio_core.py`, `routers/studio.py` | Исторические ряды БДМО 2006–2025, классификация (равные интервалы, квантили, Дженкс), импорт CSV, привязка диаграмм (`polylabel`) |
| ДЗЗ и Гидрология | `sentinel_runtime.py`, `routers/remote_sensing.py`, `hydrology_runtime.py`, `routers/hydrology.py` | Численные индексы Sentinel-2 L2A (20 м пилот), водосборы HydroBASINS и сеть HydroRIVERS (при установке ресурса) |
| Образовательная система | `education_store.py`, `education_templates.py`, `routers/education.py` | Учебные группы, приглашения, 14 шаблонов, версионированные задания, неизменяемые снимки, рецензии, CSV |
| Учебные атласы (3.0) | `atlas_store.py`, `atlas_demos.py`, `routers/atlases.py` | Библиотека, конструктор из 13 типов блоков, публикация неизменяемых версий, назначения группам, WAL-чтение |
| Мониторинг и методика | `geodata_catalog.py`, `geodata_monitor.py`, `routers/methodology.py` | Реестр наборов данных, лицензий, проверка качества `check_geodata_quality.py`, системные метрики Admin 2.0 |

## 3. Клиентский слой и защита ресурсов

- Единый дизайн-каркас: `public/design-system.css`, `public/nav.js`, `public/nav.css`, `public/theme.js`.
- Картографические движки: **Leaflet** (`index.html`, `quiz.js`, `analytics.js`, региональные карты) и **MapLibre GL JS** (`maps3d.js`, `laboratory.js`, `timeline.js`, `studio.js`, `remote-sensing.js`, `hydrology.js`). Экземпляры `Chart.js` и карты WebGL освобождаются при переключении/закрытии (`destroy()` / `remove()`, включая `pagehide`).
- Контентная политика (`Content-Security-Policy`) ограничивает скрипты проверенными доменами и CDN; `/public/maps/*` защищён проверкой авторизации и флагом `RUSSIA_MAP_ENABLED=False`.
- Для офлайн-кэширования статических ресурсов используется `sw.js` (`geoatlas-public-v10`), исключающий кэширование приватных и HTML-маршрутов.
