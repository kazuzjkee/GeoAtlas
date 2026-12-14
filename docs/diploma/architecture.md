# Архитектура платформы GeoAtlas

Описание соответствует фактическому состоянию кода (`GeoAtlas 3.6.0`, коммит `be439564`). Приложение построено как модульный веб-монолит на **FastAPI** поверх **SQLite WAL** и подготовленных георесурсов, без внешних брокеров сообщений и распределённых СУБД.

## 1. Общая архитектура системы

```mermaid
flowchart TB
    subgraph Client["Клиентский слой (Браузер, 320–2560 px, PWA)"]
        UI["HTML5 / CSS3 Design System (Light/Dark, WCAG 2.2 AA)"]
        Leaflet["Leaflet.js + Folium (региональные карты, паспорта, практикум)"]
        MapLibre["MapLibre GL JS 4.7.1 (3D-рельеф, Лаборатория, Time Atlas, Studio, ДЗЗ)"]
        Charts["Chart.js 4.4.3 (аналитика, паспорта, админ-панель)"]
        SW["Service Worker sw.js (geoatlas-public-v26, только публичные ассеты)"]
    end

    subgraph Proxy["Сетевой контур"]
        RP["Reverse Proxy (TLS, X-Forwarded-*, изоляция порта 8067)"]
    end

    subgraph Backend["Сервер приложений (Python 3.11 / FastAPI / Uvicorn)"]
        Core["server.py (Auth, CSRF, CSP, GZip=4, кэши, карты, дуэли WS/HTTP, Admin 2.0)"]
        Routers["routers/: laboratory, education, timeline, studio, remote_sensing, hydrology, atlases, methodology, legal, statistics, help"]
        Engines["Вычислительные и доменные модули: lab_engine, terrain*, sentinel_runtime, hydrology_runtime, studio_core, timeline_core, map_manager, geo_statistics, statistics_table, auth_service, legal_store, backup_service"]
    end

    subgraph Storage["Хранилище и георесурсы"]
        SQLite[("SQLite WAL: geoatlas.db (schema_migrations v1–v9)")]
        UserMaps["Постоянный каталог user_maps/ (Map Manager)"]
        Geodata["Статические георесурсы: public/maps/*, geodata/terrain/*.mbtiles, geodata/sentinel/*.npz"]
        Backups["Каталог резервных копий geoatlas_backups (.db, .json SHA-256, -maps.tar.gz)"]
    end

    Client <-->|"HTTPS / REST JSON / PNG / PBF / HTTP polling"| RP
    RP <-->|"HTTP / WS"| Core
    Core --> Routers
    Core --> Engines
    Routers --> Engines
    Engines --> SQLite
    Engines --> UserMaps
    Engines --> Geodata
    Engines --> Backups
```

## 2. Диаграмма компонентов бэкенда и клиентских модулей

```mermaid
flowchart LR
    subgraph FrontendModules["Веб-интерфейсы"]
        Landing["index.html (слайд-шоу 3.2)"]
        AuthUI["auth.html (/login, /register)"]
        MapsUI["public/maps/*.html + quiz.js + map-workspace.js"]
        GISUI["analytics, maps3d, laboratory, timeline, studio, remote-sensing, hydrology"]
        EduUI["education.html, atlases.html, practicum.html, dictionary.html, help.html"]
        AdminUI["admin.html + admin.js + map-manager-admin.js + statistics-admin.js"]
    end

    subgraph API["FastAPI маршрутизация"]
        ServerPy["server.py"]
        R_GIS["routers/laboratory.py, studio.py, timeline.py, remote_sensing.py, hydrology.py"]
        R_Edu["routers/education.py, atlases.py, help.py, methodology.py"]
        R_Admin["routers/statistics.py, legal.py + /api/admin/*"]
    end

    subgraph Domain["Доменный слой и хранилища"]
        Auth["auth_service.py + legal_store.py"]
        DB["db.py (_read_conn WAL, BEGIN IMMEDIATE)"]
        Stores["education_store.py, atlas_store.py, geo_statistics.py, map_manager.py"]
        GeoEng["lab_engine.py, terrain.py, terrain_metrics.py, terrain_contours.py, sentinel_runtime.py"]
        Monitor["geodata_monitor.py + backup_service.py"]
    end

    Landing & AuthUI & MapsUI --> ServerPy
    GISUI --> R_GIS
    EduUI --> R_Edu
    AdminUI --> R_Admin
    ServerPy --> Auth & DB & Monitor
    R_GIS --> GeoEng & Stores
    R_Edu --> Stores & DB
    R_Admin --> Stores & Monitor & Auth
```

## 3. Диаграмма развёртывания (CI/CD, GHCR, Docker и Portainer)

```mermaid
flowchart LR
    Dev["Разработка (ветка main)"] -->|"git push origin main"| GH["GitHub Repository (kazuzjkee/GeoAtlas)"]

    subgraph GHA["GitHub Actions"]
        CI["CI Workflow (Python 3.11, pytest, JS/geodata checks)"]
        DockerBuild["Build & Publish Docker Image (fetch dem-v1, topo-v1, sentinel-v1 + docker_smoke.py)"]
    end

    GH --> CI
    GH --> DockerBuild
    DockerBuild -->|"Публикация неизменяемого тега sha-<commit>"| GHCR["GitHub Container Registry (ghcr.io/kazuzjkee/geoatlas)"]

    subgraph Host["Сервер развёртывания (ручное обновление администратором)"]
        Portainer["Portainer / Docker Compose (init: true, stop_grace_period: 25s, log rotation)"]
        Container["Контейнер geoatlas_app (uvicorn :8000, /api/health, /api/health/live)"]
        VolData[("Docker Volume: geoatlas_data (/app/data)")]
        VolBak[("Docker Volume: geoatlas_backups (/app/backups)")]
        RP2["Reverse Proxy (TLS)"]
    end

    GHCR -.->|"Ручной pull тега sha-..."| Portainer
    Portainer --> Container
    Container --- VolData
    Container --- VolBak
    RP2 --> Container
```

> В текущей конфигурации production не обновляется автоматически после `git push`; для безопасного обновления используется фиксированный тег `ghcr.io/kazuzjkee/geoatlas:sha-<commit>` после предварительного бэкапа `geoatlas_data`.

## 4. Диаграмма вариантов использования (по ролям)

```mermaid
flowchart LR
    Guest(("Гость"))
    Student(("Студент"))
    Teacher(("Преподаватель"))
    Admin(("Администратор"))

    Guest --> UC1["Просмотр главной 3.2, /methodology и правовых документов"]
    Guest --> UC2["Регистрация, подтверждение email, вход / восстановление пароля"]

    Student --> UC3["Изучение карт, паспортов, 3D-рельефа, Time Atlas, ДЗЗ"]
    Student --> UC4["Пространственный анализ в Лаборатории и Map Studio"]
    Student --> UC5["Прохождение практикума, словаря, дуэлей 1v1 и атласов"]
    Student --> UC6["Выполнение и отправка неизменяемых снимков заданий Education"]
    Student --> UC7["Кабинет конфиденциальности (152-ФЗ): выгрузка, согласия, сессии"]

    Teacher --> UC8["Управление учебными группами и инвайтами"]
    Teacher --> UC9["Создание заданий из 27 шаблонов и учебных атласов"]
    Teacher --> UC10["Ручная проверка сдач, замечания, оценки и экспорт журнала"]

    Admin --> UC11["Map Manager: импорт, валидация и публикация регионов (ZIP/GeoJSON)"]
    Admin --> UC12["Data Manager: импорт CSV/XLSX, версионирование и откат статистики"]
    Admin --> UC13["Мониторинг SQLite/геоданных, бэкапы, аудит, обращения 152-ФЗ"]
```

## 5. Диаграмма последовательности: авторизация и защита сессии

```mermaid
sequenceDiagram
    actor U as Пользователь
    participant B as Браузер (auth.html)
    participant S as FastAPI (server.py)
    participant A as auth_service.py
    participant D as SQLite (users, user_sessions)

    U->>B: Ввод email/логина и пароля
    B->>S: POST /api/auth/login (Sec-Fetch-Site / Origin)
    S->>S: Проверка CSRF Origin и rate limit login:{ip}:{id}
    S->>D: Поиск пользователя (_read_conn) / кэш преподавателей
    S->>A: Проверка пароля (scrypt; авто-апгрейд legacy SHA-256)
    alt Учётные данные верны
        S->>A: Генерация токена сессии и SHA-256 хеша
        S->>D: INSERT INTO user_sessions + аудит входа
        S-->>B: 200 OK + HttpOnly/SameSite cookie сессии
        B->>S: GET /api/auth/me
        S-->>B: Профиль, роль, бейдж ЮФУ
    else Ошибка проверки
        S-->>B: 401 Unauthorized (или 429 при превышении лимита)
    end
```

## 6. Диаграмма последовательности: импорт и публикация статистики (Data Manager)

```mermaid
sequenceDiagram
    actor A as Администратор
    participant UI as Панель /admin (Data Manager)
    participant R as routers/statistics.py
    participant P as statistics_table.py
    participant G as geo_statistics.py
    participant D as SQLite (stat_sets..stat_events)

    A->>UI: Загрузка CSV или XLSX
    UI->>R: POST /api/admin/statistics/import
    R->>P: Потоковый разбор и защита от ZIP-бомб, формул, activeX
    P-->>R: Таблица строк, кодировка, предпросмотр колонок
    R->>G: Создание черновика (stat_versions state='draft') + сопоставление ОКТМО
    G->>D: Транзакция BEGIN IMMEDIATE
    G-->>UI: Отчёт валидации (совпадения, пропуски, ошибки кодов)
    A->>UI: Подтверждение источника и публикация
    UI->>R: POST /api/admin/statistics/{id}/publish
    R->>G: Проверка прав, единиц, диапазонов и смена stat_sets.active
    G->>D: Атомарный UPDATE + запись в stat_events
    G->>G: clear_published_cache()
    G-->>UI: 200 OK (новая опубликованная версия доступна в картах и паспортах)
```

## 7. Диаграмма последовательности: выполнение и проверка учебного задания (Education)

```mermaid
sequenceDiagram
    actor T as Преподаватель
    actor S as Студент
    participant E as routers/education.py
    participant Store as education_store.py
    participant Tool as Инструмент (Лаборатория / Time Atlas / Studio)

    T->>E: Создание группы и задания из шаблона (27 шаблонов)
    E->>Store: Сохранение edu_assignments + edu_assignment_versions
    S->>E: Вступление по инвайту и открытие списка заданий
    E->>Store: _read_conn() проверка членства и выдача условий
    S->>Tool: Проведение анализа / построение карты
    S->>E: Сохранение черновика (edu_work) и отправка работы
    E->>Store: Фиксация неизменяемого снимка в edu_submissions (BEGIN IMMEDIATE)
    T->>E: Просмотр сдачи, комментарий и оценка (ручная проверка)
    E->>Store: Запись в edu_reviews + уведомление в edu_notifications
    S->>E: Просмотр статуса, замечаний и оценки в кабинете
```
