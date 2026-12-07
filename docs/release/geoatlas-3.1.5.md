# Релиз GeoAtlas 3.1.5 — Final UX, Education & Accessibility Release

Дата релиза: **08.12.2026**
Ветка: `main` | Версия приложения: `3.1.5` (`server.py`, `Dockerfile`, `sw.js` `geoatlas-public-v15`)

Этот релиз объединяет три завершающих этапа продуктового и пользовательского качества — **3.1.3 Education UX**, **3.1.4 Accessibility (WCAG 2.2 AA)** и **3.1.5 Final Polish**, а также закрепляет автоматизированный контроль GitHub Actions через `scripts/watch_ci.ps1`.

---

## 1. Education UX (`3.1.3`)

### 1.1. Учебный центр (`/education`)
- **Приоритетная лента действий (`#edu-priority-feed`)**: задачи упорядочены по срочности (*на доработке* → *требует выполнения / просрочено* → *проверено с отзывом* → *на проверке*), используют реальные статусы сервера и цвет + иконку + текст статуса (без опоры только на цвет).
- **Реальные KPI (`#edu-overview`)**: сводка по активным заданиям, требующим действия/доработки, сданным работам и доступным атласам без фиктивных показателей и фейковых рейтингов.
- **Прямые deep-link переходы в инструменты**: кнопка задания открывает целевой инструмент (`/laboratory`, `/timeline`, `/studio`) с параметрами `?assignment=<id>&return=/education`, позволяя сразу выполнить и отправить снимок работы и вернуться обратно по кнопке `← К заданию`.
- **Единый раздел «Мои материалы»**: объединены сохранённые исследования, задания, назначенные атласы, история результатов практикума/тестов (`#edu-results-history`, вынесенная из глобального верхнего меню), а также ссылки на профиль и кабинет конфиденциальности `/account/privacy`.
- **Инструменты преподавателя**: быстрое копирование кода приглашения (`#edu-invite-copy`), выбор целевого инструмента (`#edu-assignment-tool`) и учебного атласа (`#edu-assignment-atlas`), прозрачные пустые состояния при отсутствии групп/работ/отправок, сброс фильтра группы (`#edu-teacher-scope-clear`), журнал проверки и ведомость `#edu-gradebook`.

### 1.2. Библиотека и ридер атласов (`/atlases`)
- Выведен явный счётчик каталога (`#at-library-count`) без дублирования статусного сообщения и добавлен быстрый сброс фильтров (`#at-reset-filters`).
- Добавлен баннер предпросмотра (`#at-preview-banner`) и ссылка возврата к исходному заданию/разделу (`#at-return-link`), сохранён прогресс чтения глав.

---

## 2. Доступность WCAG 2.2 AA (`3.1.4`)

- **Модуль доступности [`public/a11y.js`](../public/a11y.js) (`window.GeoAtlasA11y`)**:
  - автоматическая ссылка быстрого пропуска навигации `.ga-skip-link` → `#ga-main` (с сохранением специализированных якорей `#main-content`, `#dict-main`, `#m3d-shell`);
  - единый live-регион (`#ga-a11y-live`, `aria-live="polite"`, `aria-atomic="true"`) для динамических статусов и уведомлений;
  - универсальная ловушка фокуса `trapFocus()` (цикл `Tab`/`Shift+Tab`, закрытие по `Escape`, восстановление фокуса на триггер);
  - генерация раскрываемых семантических HTML-таблиц данных (`attachChartDataTable`) для графиков Chart.js (`analytics.js`, `timeline.js`, `hydrology.js`, `studio.js`, `laboratory.js`);
  - автоматическая локализация `aria-label`/`title` контролов карт Leaflet и MapLibre (`enhanceMapControls`).
- **Навигация и единое рабочее пространство карт ([`public/nav.js`](../public/nav.js), [`public/map-workspace.js`](../public/map-workspace.js))**:
  - автоматическое подключение `/public/a11y.js` через `nav.js`;
  - клавиатурная навигация в меню «Все разделы» (`role="menuitem"`, `ArrowDown`/`ArrowUp`/`Home`/`End`, `Escape` с возвратом фокуса на `#ga-more-btn`);
  - полная семантика WAI-ARIA `combobox`/`listbox`/`option`/`aria-activedescendant` в поиске по объектам карты, `role="menu"`/`menuitem` в меню экспорта, `aria-pressed` + возврат фокуса в полноэкранном режиме и при закрытии карточки объекта по `Escape`.
- **Дизайн-система ([`public/design-system.css`](../public/design-system.css))**:
  - контрастность токенов светлой и тёмной тем, заметные кольца `:focus-visible`, минимальные touch-target цели 44 px для ключевых мобильных контролов и поддержка `prefers-reduced-motion` (с сохранением обязательного слайд-шоу и HUD на главной странице).
- **Известные ограничения карт для скринридеров**: подробно и честно задокументированы в [отчёте по доступности](../development/accessibility-report.md) (ограничения прямого указания вершин/полигонов на WebGL/Canvas-картах и имеющиеся клавиатурные компенсации).

---

## 3. Финальная визуальная полировка и надёжность (`3.1.5`)

- Единые повторно используемые классы состояний в `design-system.css`: `.ga-empty`, `.ga-loading`, `.ga-alert*`, `.ga-status-pill*`, `.ga-table-wrap`, `.ga-assignment-back`.
- Устранены гонки устаревших сетевых запросов и утечки ресурсов (`AbortController`, версии запросов, очистка экземпляров Chart.js/карт, `URL.revokeObjectURL`, таймеров и `MutationObserver` на `pagehide`) в `analytics.js`, `timeline.js`, `hydrology.js`, `studio.js`, `laboratory.js`, а также устранено состояние гонки инициализации `#edu-teacher` в `public/education.js`.
- Восстановлены стили `.ga-ws-search-input` в `public/map-workspace.css` для корректного тёмного фона и полной ширины поля поиска на картах.
- Обновлён Service Worker `sw.js` до версии кэша `geoatlas-public-v15` с включением `/public/design-system.css`, `/public/a11y.js`, `/public/education.css`, `/public/education.js`.
- Добавлен сценарий [`scripts/watch_ci.ps1`](../../scripts/watch_ci.ps1) и модульные тесты [`tests/test_watch_ci.py`](../../tests/test_watch_ci.py) для надёжного отслеживания GitHub Actions (`CI` и `Build and Publish Docker Image`) по конкретному commit SHA без смешения запусков.

---

## 4. Сохранённые инварианты

- Презентационное слайд-шоу на главной странице (`index.html`, HUD, колесо/клавиатура на desktop, обычная прокрутка на mobile и при `prefers-reduced-motion`).
- Автоматическое отображение рек и водоёмов на региональных картах.
- Обязательная авторизация для защищённых разделов и аналитики (без гостевого доступа) и политика регистрации, разделяющая техническую доступность (`GEOATLAS_REGISTRATION_ENABLED`) и юридическую готовность оператора (`public_launch_ready`).
- Постоянное хранение и редактирование пользовательских карт (Map Manager).
- Исключение скрытых/экспериментальных регионов (`russia`, `adygey`, `volgograd`, `astrakhan`, `stavropol`) и ограниченных лицензиями ресурсов (`GEOATLAS_HYDROLOGY_ENABLED=0` в production, `GADM`).
