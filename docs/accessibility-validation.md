# GeoAtlas 3.8.0 — Валидация доступности (WCAG 2.2 AA), Центра помощи и обратной связи

Документ фиксирует реализованные требования доступности, клавиатурной навигации, контрастности, адаптивности, глубоких ссылок Центра помощи и канала технических обращений пользователей («Сообщить о проблеме»).

## 1. Клавиатурная навигация, фокус и ARIA-семантика

| Область | Реализация | Файлы |
| --- | --- | --- |
| Skip-link | Автоматическая ссылка «Перейти к основному содержимому» (`.ga-skip-link`, `min-height: 44px`, `z-index: 10000`) с переносом фокуса в `<main>` / `#ga-main` | `public/a11y.js`, `public/design-system.css` |
| Вложенные focus-traps | Стек активных ловушек `trapStack` в `GeoAtlasA11y.trapFocus`: цикличный `Tab`/`Shift+Tab`, перехват `Escape` с `stopPropagation()` только для верхнего диалога, гарантированный возврат фокуса на триггер (с `fallbackFocus`, если триггер находился внутри закрытого меню) | `public/a11y.js` |
| Вкладки (`role="tablist"`) | Автоматическая клавиатурная навигация `ArrowLeft`/`ArrowRight` (и `ArrowUp`/`ArrowDown` для вертикальных), `Home`, `End` в `GeoAtlasA11y.initTablistKeyboard` | `public/a11y.js` |
| Навигация и меню | `#ga-more-menu`: `ArrowDown`/`ArrowUp`/`Home`/`End`, активация `Space`/`Enter`, закрытие по `Escape` (возврат фокуса на `#ga-more-btn`) и автоматическое закрытие при выходе фокуса по `Tab` (`focusout`), синхронизация `aria-expanded` и `aria-hidden` | `public/nav.js`, `public/nav.css` |
| Мобильный drawer | `#ga-mobile-drawer`: синхронизация `aria-expanded`/`aria-hidden`, захват фокуса через `GeoAtlasA11y.trapFocus`, закрытие по `Escape` с возвратом фокуса на `#ga-mobile-toggle` | `public/nav.js`, `public/nav.css` |
| Live-анонсы | Политика `aria-live="polite"` / `"assertive"` в `#ga-a11y-live` для переходов в Центре помощи, галереи lightbox и отправки технических обращений | `public/a11y.js`, `public/help.js`, `public/nav.js` |
| Движение | Поддержка `@media (prefers-reduced-motion: reduce)` с отключением анимаций и переходов | `public/design-system.css` |

## 2. Контрастность (Light / Dark) и контрольные разрешения

- **Токены дизайн-системы (`public/design-system.css`, `public/nav.css`):**
  - Светлая тема: `--ga-text` (`#0F172A`), `--ga-text-muted` (`#475569`), `--ga-text-subtle` (`#526071`), `--ga-primary` (`#1D4ED8`) на `#FFFFFF`/`#F4F6FA` — соответствуют WCAG 2.2 AA (`>= 4.5:1`).
  - Тёмная тема: `--ga-text` (`#F8FAFC`), `--ga-text-muted` (`#CBD5E1`), `--ga-primary` (`#60A5FA`), а также повышенные контрастные семантические токены `--ga-success` (`#4ADE80`), `--ga-warning` (`#FBBF24`), `--ga-danger` (`#F87171`) на `#0F172A` (`> 7:1`).
  - Индикатор фокуса `:focus-visible`: `2px solid var(--ga-primary)` + `--ga-focus-ring` с `outline-offset: 2px`.
- **Адаптивные брейкпоинты и сенсорные цели:**
  - Проверенные ширины экрана: `320px`, `390px`, `430px`, `768px`, `1366px`, `1920px` (отсутствие горизонтального переполнения).
  - Мобильные цели нажатия `>= 44×44 px`: `.ga-btn`, `.nav-mobile-toggle`, `#student-profile-badge` (`<= 480px`), `.nav-drawer-link`, `.ga-help-link` (`<= 768px`).

## 3. Центр помощи: глубокие ссылки и Lightbox

- **Глубокие ссылки (`help_center.py`, `public/help.js`):**
  - Поддерживаются форматы `/help#<id>`, `/help?topic=<id|alias>`, `/help?guide=<id|alias>`, `/help?section=<section>` и `/help?q=<запрос>`.
  - Словарь `aliases` в `/api/help` фильтруется по роли пользователя (служебные алиасы `data`, `manager` не раскрываются анонимам и студентам), при этом состав и количество руководств `GUIDES` сохранены без изменений.
  - При открытии руководства обновляется `document.title`, фокус переводится на `<h2 tabindex="-1">`, доступна кнопка «Скопировать ссылку» (`#copy-guide-link`).
- **Клавиатурный Lightbox (`help.html`, `public/help.js`, `public/help.css`):**
  - `<dialog id="zoom">` поддерживает `Escape` (с гарантированным возвратом фокуса на нажатую кнопку `.preview`), `ArrowLeft` / `ArrowRight` / `Home` / `End` для переключения иллюстраций, счётчик `#zoom-counter`, подпись `#zoom-caption`, захват фокуса через `GeoAtlasA11y.trapFocus` и закрытие по клику на подложку.

## 4. Техническая обратная связь («Сообщить о проблеме»)

- **Точки входа:** меню «Все разделы», мобильный drawer, общий футер (полный, компактный и всплывающий на полноэкранных модулях), шапка `/help`.
- **7 категорий:** `map_layer`, `data_stats`, `ui_a11y`, `auth_access`, `performance`, `education`, `other`.
- **Приватность по умолчанию (Zero PII / Zero Secrets):**
  - Автоматически подставляются только безопасные редактируемые поля: `module` (по белому списку `pathname`, без query-параметров и токенов), `region` (`rostov`/`krasnodar`), `app_version`.
  - Cookie, токены, параметры URL, IP и User-Agent не собираются и не сохраняются.
  - На сервере (`legal_store.py`) `module` дополнительно очищается от `?query` и `#hash`, текстовые поля проверяются `_clean()` от HTML/JS-инъекций.
- **Администрирование:** отдельная секция «Технические обращения пользователей» внутри `/admin` → вкладка `tab-legal-compliance` с фильтрами по 4 статусам (`new`, `in_review`, `resolved`, `closed`) и 7 категориям, комментарием и журналом истории переходов (`history_json`), без затрагивания существующих жалоб 149-ФЗ (`content_reports`).

## 5. Проверка

```powershell
# Синтаксис JS
node --check public/a11y.js
node --check public/nav.js
node --check public/help.js
node --check public/admin.js

# Целевые автотесты (Python 3.11)
python -m pytest tests/test_ux_a11y_380.py tests/test_help.py tests/test_legal_compliance.py -v
```
