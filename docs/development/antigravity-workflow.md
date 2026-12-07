# Рабочее окружение Antigravity в GeoAtlas

Документ описывает проверенную конфигурацию Antigravity для дальнейшей разработки GeoAtlas в ветке `main`.

## 1. Установленная версия и фактическая доступность возможностей

На рабочей станции проверена установка **Antigravity 2.38.0** (Antigravity IDE / Desktop) и сверены официальные спецификации (`https://antigravity.google/docs/hooks.md`, `slash-commands.md`, `features.md`):

| Возможность | Статус и фактические ограничения |
| --- | --- |
| Правила проекта (`AGENTS.md`) | Поддерживается на уровне корня репозитория (лимит одного файла — 24 000 байт). Единый файл правил без дублирования. |
| Lifecycle Hooks (`.agents/hooks.json`) | Поддерживаются события `SessionStart`, `PreInvocation`, `PreToolUse`, `PostToolUse`, `PostInvocation`, `Stop`. Поддерживается только `type: "command"` (синхронное выполнение; на Windows команды запускаются через `cmd /c` с рабочим каталогом `.agents/`). Автономный `agy` CLI не установлен в `PATH`. |
| `/swarm` | Доступен как координируемая команда; без явного `workspace: "inherit"` режим `"branch"` создаёт изолированные копии. При любых рисках пересечения файлов или веток используется последовательный Orchestrator в `main`. |
| `/browser` | Встроенный браузерный субагент (`browser`) для визуальной приёмки и UI-проверок; воспроизводимые автотесты продолжают выполняться через Playwright (`tests/*_browser.py`). |
| Checkpoint-восстановление | Реализовано через компактный файл `docs/development/checkpoint.md`, автоматически подгружаемый в `SessionStart`. |

> Глобальные настройки пользователя (`~/.gemini/config/`) не изменялись и в Git не включаются; вся проектная автоматизация переносима и хранится в `.agents/`.

## 2. Постоянные правила (`AGENTS.md`)

Все постоянные ограничения сведены в [AGENTS.md](../../AGENTS.md) без дублирования:
- Работа исключительно в `main` без создания новых веток или `git worktree`.
- После прохождения тестов — обязательный commit и `git push origin main` (при этом автоматический деплой production запрещён).
- Защита рабочей SQLite (`geoatlas_data/`), запрет `docker compose down -v` и чтения секретов (`.env`, `secret_config.json`, `*.key`, `*.pem`).
- Сохранение слайд-шоу главной страницы, автоматического отображения рек и водоёмов на региональных картах, обязательной авторизации, а также запрет включения отключённых регионов и ограниченных лицензиями ресурсов (`HydroSHEDS`, `GADM`), повторного скачивания существующих геоданных и генерации фиктивных данных.
- Использование **Python 3.11.x** для проверок (`pytest`, `import server`, `scripts/check_geodata_quality.py`, `node --check`, `docker compose config -q`, `git diff --check`).

## 3. Хуки жизненного цикла (`.agents/hooks.json`)

Конфигурация [`.agents/hooks.json`](../../.agents/hooks.json) использует относительные пути от `.agents/`:

1. **`SessionStart`** ([`.agents/hooks/session_start.py`](../../.agents/hooks/session_start.py)):
   - считывает текущую ветку, последний коммит и число незафиксированных файлов (без раскрытия секретов);
   - предупреждает, если активна не ветка `main`;
   - подгружает компактный [checkpoint.md](checkpoint.md) и напоминает о `AGENTS.md`.
2. **`PreInvocation`** ([`.agents/hooks/pre_invocation.py`](../../.agents/hooks/pre_invocation.py)):
   - срабатывает **не более одного раза за ход** (`invocationNum == 1`) и возвращает `{}` для обычных запросов (не раздувая контекст и не вставляя файлы целиком);
   - добавляет краткое целевое напоминание только при наличии рисковых ключевых слов (`production`, `worktree`, `branch`, `geoatlas_data`, `.env`, `secret`, `russia`, `hydrosheds`, `/swarm`).
3. **`PreToolUse`** ([`.agents/hooks/pre_tool_use.py`](../../.agents/hooks/pre_tool_use.py)) для `run_command|read_file|write_file|edit_file`:
   - **`deny`**: блокирует `git reset --hard`, `git clean -fd/-f`, `git push --force`, `git worktree add`, `git checkout -b`, `git switch -c`, `git branch -D`, `docker compose down -v`, `docker volume rm ... geoatlas_data`, удаление/прямой доступ к `geoatlas_data/`, чтение `.env` (кроме `.env.example` и `.env.test`), `*.key`/`*.pem` и `secret_config.json`.
   - **`ask`**: запрашивает подтверждение перед `docker compose up` или командами деплоя в Portainer.
   - **`allow`**: пропускает все штатные локальные проверки (`pytest`, `node --check`, `git status/diff/add/commit/push origin main`, `docker compose config -q`, `docker build`, чтение исходников и `.env.example`).

## 4. Схема работы `/swarm`

Команда `/swarm` применяется **только** для задач с реально независимыми направлениями изменений:

| Роль | Область ответственности и файлы (не пересекаются) |
| --- | --- |
| `Orchestrator` | Планирование, координация, интеграция общих точек, запуск итоговых тестов, commit и push в `main`. |
| `Frontend` | `*.html`, `public/*.css`, `public/*.js`, UI-компоненты и адаптивность. |
| `Backend` | `server.py`, `routers/*.py`, `db.py`, `*_core.py`, `*_store.py`, API и SQLite-миграции. |
| `QA` | `tests/test_*.py`, `tests/test_*_browser.py`, запуск проверок на изолированных директориях. |
| `Reviewer` | Только чтение: аудит регрессий, безопасности, лицензий и соответствия `AGENTS.md`. |

**Обязательные ограничения `/swarm` для GeoAtlas:**
- Использовать `workspace: "inherit"` — создавать отдельные worktree или ветки запрещено.
- Двум агентам нельзя одновременно редактировать один и тот же файл.
- Коммит и `git push origin main` выполняет **только `Orchestrator`**.
- Если задача затрагивает общие узкие файлы или требует синхронных шагов, вместо `/swarm` используется последовательный режим `Orchestrator`.

Пример запуска:
```text
/swarm Разделить правки по независимым зонам (workspace: inherit): Backend — API и тесты API; Frontend — интерфейс и стили модуля; QA — Playwright-тест на 320..1920 px; Reviewer — проверка безопасности и соответствия AGENTS.md. Коммит и push в main выполняет только Orchestrator.
```

## 5. Проверка интерфейсов: `/browser` и Playwright

- **`/browser`** используется для быстрой визуальной приёмки на изолированном локальном стенде (`http://127.0.0.1:<port>`): проверка light/dark тем, мобильных (`320`, `390`, `768 px`) и desktop (`1366`, `1920 px`) ширин, ошибок консоли и скриншотов «до / после» UX-изменений.
- **Playwright-тесты (`tests/test_*_browser.py`)** остаются обязательной воспроизводимой регрессионной проверкой; `/browser` дополняет их, но не заменяет.

Пример команды:
```text
/browser Открой http://127.0.0.1:8131/analytics на 390x844 и 1366x900, проверь светлую и тёмную темы, поиск по району, полноэкранный режим с выходом по Esc и отсутствие ошибок консоли.
```

## 6. Механизм checkpoint и восстановление сессии

Актуальное состояние фиксируется в [docs/development/checkpoint.md](checkpoint.md) (7 кратких полей: задача, выполнено, осталось, изменённые файлы, результаты проверок, последний коммит, следующее действие).

Порядок действий после обрыва сессии:
1. `SessionStart` автоматически передаёт содержимое `checkpoint.md` и текущий статус Git.
2. Агент сверяет `git status --short --branch` и продолжает с **«Следующего необходимого действия»**, не повторяя уже завершённые и проверенные шаги.
3. По завершении этапа `checkpoint.md` обновляется перед финальным коммитом.

## 7. Безопасная проверка хуков и окружения

```powershell
# Проверка схемы и безопасных/блокируемых сценариев хуков на Python 3.11.18
& "$env:TEMP\geoatlas-py311\Scripts\python.exe" -m pytest tests/test_antigravity_hooks.py -v

# Имитация прямого вызова Windows-раннером Antigravity из каталога .agents/
cmd /c "cd /d .agents && python hooks/session_start.py < NUL"
```

## 8. Отслеживание GitHub Actions (`scripts/watch_ci.ps1`) и опыт GeoAtlas 3.1.5

После `git push origin main` контроль удалённого CI и Docker-публикации выполняется через скрипт [`scripts/watch_ci.ps1`](../../scripts/watch_ci.ps1) (покрыт модульными тестами [`tests/test_watch_ci.py`](../../tests/test_watch_ci.py)):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/watch_ci.ps1 -Sha <full-commit-sha>
```

Скрипт фильтрует запуски строго по `head_sha` (исключая ложное чтение чужих или предыдущих прогонов) и отслеживает оба обязательных workflow (`CI` и `Build and Publish Docker Image`) до статуса `completed` и вывода итоговых ссылок.

**Практические выводы по инструментам Antigravity на релизе 3.1.5:**
- `/swarm` с явным `workspace: "inherit"` и непересекающимися зонами (`frontend`, `education`, `accessibility`, затем `verifier`) ускорил параллельную доработку HTML/CSS/JS без конфликтов слияния, однако требует обязательной финальной интеграции и регрессионной проверки через единый `Orchestrator` (на стыке `education` + `accessibility` и в CSS workspace были выявлены точечные интеграционные дефекты).
- `/browser` эффективен для быстрой живой проверки клавиатурного фокуса, тем и скрытых визуальных дефектов (обнаружены дубликат счётчика на `/atlases` и обрыв стиля `.ga-ws-search-input` в тёмной теме `/analytics`), но требует явного запуска изолированного локального стенда с временным `GEOATLAS_DATA_DIR` и не заменяет Playwright-наборы `tests/test_*_browser.py`.
- Проектные хуки `.agents/hooks.json` (`SessionStart` и `PreInvocation`) отработали предсказуемо без раздувания контекста, возвращая напоминания только при срабатывании защитных триггеров.
