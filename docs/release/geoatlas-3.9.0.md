# GeoAtlas 3.9.0 — UX Refinement, Product Simplification & Safe Portainer Non-Root Migration

- **Дата:** 2026-12-14
- **Ветка:** `main`
- **Базовый релиз:** GeoAtlas 3.8.0 (`0f43c8ef62c2fbd25bc0503704c769ffabf18897`)
- **Промежуточный хотфикс P0:** `7fa574c66049cc3efd5edb9979d37ee16f471a59` (CI `49194054022`, Docker/GHCR `49194053987`)

---

## 1. Этап P0 — Безопасная миграция прав Docker volumes без SSH (Portainer Web UI)

Решена критическая ошибка запуска production-контейнера `exit 77` после перехода приложения на непривилегированного пользователя `10001:10001` на существующих `root`-volumes (`geoatlas_data`, `geoatlas_backups`):

- [`scripts/migrate_volume_permissions.py`](../../scripts/migrate_volume_permissions.py):
  - Двухфазная предварительная проверка всех целевых volumes (`plan_all_targets`) до любых изменений прав.
  - Флаг `--require-existing-db` (защита от ошибочно созданного пустого volume, код возврата `3`, проверка `PRAGMA integrity_check=ok`).
  - Флаг `--backup-first` (горячее резервное копирование через SQLite Backup API в `/app/backups/pre-nonroot-<UTC>/` + пробное восстановление во временный каталог до `chown`/`chmod`).
  - Флаг `--verify-nonroot` (запуск `entrypoint_check.py` и проверка чтения/записи SQLite от имени `10001:10001`, код возврата `4` при ошибке).
- [`docker-compose.yml`](../../docker-compose.yml): добавлен opt-in сервис `volume_migrator` (`profiles: [migrate]`, `network_mode: none`, `read_only: true`, минимальные capabilities `CHOWN, FOWNER, DAC_OVERRIDE, SETUID, SETGID`), при этом `geoatlas` и `backup` остаются строго непривилегированными (`10001:10001`).
- [`scripts/entrypoint_check.py`](../../scripts/entrypoint_check.py), [`docs/operations.md`](../operations.md), [`docs/disaster-recovery.md`](../disaster-recovery.md): пошаговая инструкция миграции через веб-интерфейс Portainer без SSH (Способ А: `Containers → Add container`; Способ Б: `COMPOSE_PROFILES=migrate`).
- Проведена полная 11-шаговая репетиция на локальном Docker Engine `29.9.3` с синтетическими `0:0` volumes версии схемы `v9` → успешное обновление до `v10`, сохранение пользователей, результатов, карт и статистики, запись и резервное копирование от `10001:10001` и перезапуск без повторной миграции.

---

## 2. Этапы P1–P4 — UX-ревизия, адаптивное слайд-шоу и упрощение интерфейса

- **Ревизия функций ([`docs/feature-review.md`](../feature-review.md)):** 20 функциональных модулей оценены по 9 критериям; зафиксирован список из 4 кандидатов на возможное удаление кода в будущих релизах (только после согласования владельца; ни один рабочий модуль, маршрут API или таблица SQLite в 3.9.0 не удалены).
- **Декомпозиция главной страницы:** [`index.html`](../../index.html) сокращён с `8 167` строк до ~460 строк с вынесением стилей в [`public/landing.css`](../../public/landing.css) и логики в [`public/landing.js`](../../public/landing.js). Удалены 5 синтетических/демонстрационных блоков; сохранены реальные показатели (`/api/stats/overview`, `/api/stats/visits`, `/api/dictionary/term-of-the-day`, `/api/analytics/historical`) и автоматический fallback фоновой карты CARTO → Esri.
- **Адаптивное полноэкранное слайд-шоу (6 слайдов):** подтверждено `0` переполнений и `0` перекрытий `.hud-nav` на всех 12 настольных и ультрашироких разрешениях (`1024×600` .. `3840×2160`), 4 масштабах (`80%`–`150%`) и 3 мобильных/планшетных размерах (`320×568`, `390×844`, `768×1024`).
- **Навигация по задачам ([`public/nav.js`](../../public/nav.js)):** меню «Ещё ▾» перегруппировано в 5 понятных категорий («Изучать территории», «Анализировать данные», «Создавать карты», «Обучаться и преподавать», «Справка и профиль»), убраны дубль `/education` и отключённый `/hydrology`.
- **Исправления рабочих пространств:** устранено перекрытие компаса в `/maps3d` ([`public/maps3d.css`](../../public/maps3d.css)), обрезка вкладки «Сценарии» в `/laboratory` ([`public/laboratory.css`](../../public/laboratory.css)), добавлены сворачиваемые секции в `/studio` ([`studio.html`](../../studio.html)) и человекочитаемые названия показателей в `#edu-workspace-hub` ([`public/education.js`](../../public/education.js)).
- **Service Worker ([`sw.js`](../../sw.js)):** обновлён кэш `geoatlas-public-v30` с предкэшированием `/public/landing.css` и `/public/landing.js`.

---

## 3. Сводка проверок

- **Полный `pytest -v --tb=short` (Python `3.11.18`, изолированный `%TEMP%`):** **`328 passed, 134 skipped, 2 warnings` за `125.05 с` (`0 failed`)**.
- **Playwright (изолированный стенд `127.0.0.1:8190`):** `test_landing_browser.py` + `test_navigation_browser.py` (`23/23 passed`, включая все 12 настольных/ультрашироких разрешений `1024×600`..`3840×2160`, 4 масштаба и 3 мобильных/планшетных экрана, с живыми данными паспорта и термина дня), `test_legal_browser.py` + `test_help_browser.py` + `test_ux_32_browser.py` auth/profile (`5/5 passed`), `test_site_visits_counter.py` (`5/5 passed`).
- **Docker Smoke (`geoatlas:rc-390`):** `scripts/docker_smoke.py geoatlas:rc-390` — **PASSED** (`10001:10001`, `--read-only`, `v9 → v10`, WAL/SHM, `integrity_check=ok`, `foreign_key_check=[]`, Map Manager, статистика, WorldCover).
- **Статика и данные:** `node --check` (`sw.js`, `quiz.js`, `public/landing.js`, `public/nav.js`, `public/education.js`), `scripts/check_docs.py` (`87 Markdown files, 0 issues`), `scripts/check_geodata_quality.py` (`8 pass, 1 warn, 0 fail`), `docker compose config -q` — **OK**.

Подробные результаты аудита и измерений приведены в [`docs/ux-review.md`](../ux-review.md). Production не развёртывался автоматически.
