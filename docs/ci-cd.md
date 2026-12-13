# CI/CD и публикация контейнеров GeoAtlas (3.8.0)

Документ описывает пайплайны GitHub Actions, однократную сборку и продвижение проверенного Docker-образа, ускоренный путь для изменений документации (`docs-only`) и обязательные браузерные проверки Playwright.

## 1. Архитектура workflow

| Workflow | Файл | Триггер | Назначение |
| --- | --- | --- | --- |
| `CI` | [ci.yml](../.github/workflows/ci.yml) | `push` / `pull_request` в `main` | Классификация изменений, `check_docs.py`, `pytest`, обязательный Playwright, PR Docker smoke, итоговый `ci-gate` |
| `Build and Publish Docker Image` | [docker-publish.yml](../.github/workflows/docker-publish.yml) | `push` в `main`, `workflow_dispatch` | Однократная сборка `linux/amd64`, кэш `geodata/terrain` и `geodata/sentinel`, `docker_smoke.py`, публикация проверенного ID в GHCR |
| `Extended Browser Tests` | [browser-extended.yml](../.github/workflows/browser-extended.yml) | Расписание (`0 4 * * 0`) и `workflow_dispatch` | Расширенный набор Playwright-тестов модулей (`studio`, `timeline`, `laboratory`, `education`, `atlases`, `worldcover`, `statistics`, `ux_32`, `release_rc`) |
| `Geodata Freshness Check` | [data-freshness.yml](../.github/workflows/data-freshness.yml) | Расписание (`0 6 * * 1`) и `workflow_dispatch` | Контроль качества и актуальности геоданных (`scripts/check_geodata_quality.py`) |
| `Build and Publish DEM Terrain Assets` | [terrain-assets.yml](../.github/workflows/terrain-assets.yml) | `workflow_dispatch` | Сборка и загрузка проверенных DEM MBTiles в релиз `dem-v1` |

Имена workflow `CI` и `Build and Publish Docker Image` сохраняются неизменными для совместимости с [watch_ci.ps1](../scripts/watch_ci.ps1) и [test_watch_ci.py](../tests/test_watch_ci.py).

## 2. Однократная сборка и продвижение проверенного digest

1. При `push` в `main` Docker-образ собирается **ровно один раз** в `Build and Publish Docker Image` (дублирующая сборка из `CI` на `push` в `main` удалена; для `pull_request` оставлен отдельный шаг `pr-docker-smoke`).
2. `docker/build-push-action@v6` собирает образ с `load: true`, `push: false`, кэшем `type=gha` и кэшированием `geodata/terrain` + `geodata/sentinel`.
3. Скрипт [docker_smoke.py](../scripts/docker_smoke.py) проверяет **точный `Image ID`** собранного образа:
   - отказ с кодом `77` на немигрированном volume `0:0` и восстановление через [migrate_volume_permissions.py](../scripts/migrate_volume_permissions.py);
   - работу под не-root `10001:10001` с `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=256m`, `--security-opt no-new-privileges:true`, `--cap-drop ALL`;
   - `/api/health`, авторизацию, карты, аналитику, DEM, Sentinel-2, WorldCover, резервирование и пересоздание контейнера.
4. После smoke и до логина в GHCR workflow ждёт завершения `ci.yml` для push в main с точно тем же SHA. Предел ожидания 15 минут. Проверяются общий результат и успех classify, docs-check, test, playwright и ci-gate. Отсутствующий, пропущенный или неуспешный обязательный job исключает публикацию. Ручная сборка также требует полного CI для SHA.
5. **Тот же самый `Image ID`** без повторной пересборки тегируется и отправляется в GHCR:
   - неизменяемый тег `ghcr.io/kazuzjkee/geoatlas:sha-<7-символов>`;
   - тег `ghcr.io/kazuzjkee/geoatlas:main` обновляется **только** если `github.sha` совпадает с текущим `refs/heads/main` (защита от перезаписи `:main` устаревшим или параллельным запуском; дополнительно включён `concurrency` с `cancel-in-progress: false`).
6. Публикующий job имеет `contents: read`, `actions: read` для сверки CI и `packages: write`.

## 3. Ускоренный путь `docs-only`

- Вместо `paths-ignore` (который подвешивает обязательные проверки и приводит к статусу `skipped`) используется внутренний job `classify` и скрипт [check_docs.py](../scripts/check_docs.py).
- Файлы `docs/imports/**`, `help_center.py`, `public/**`, `help_images/**`, скрипты, тесты, код и конфиги **исключены** из `docs-only` и всегда запускают полные проверки.
- Для чисто документационных коммитов выполняется `check_docs.py`, а финальные `ci-gate` и `publish-gate` завершают оба workflow со статусом `success`, сохраняя совместимость с `scripts/watch_ci.ps1`.

В защите ветки следует требовать итоговые ci-gate и publish-gate. Проверки запускаются и для документации. В этой ветви ожидается пропуск сборки и браузерного job. Для изменений кода ci-gate требует реального успеха обоих тестовых заданий, а для PR также smoke. Настройка защиты самого репозитория отдельно не менялась.

## 4. Playwright в CI и локальный контроль

Оба браузерных задания устанавливают httpx для TestClient из conftest.py и используют mock-почту. Обязательный job проверяет четыре набора по JUnit XML и отклоняет пропуски. Расширенный workflow запускается по расписанию или вручную, использует отдельный тестовый аккаунт для паспортов и каталог временной БД для release_rc. Он покрывает подмножество локальных 25 файлов.

- В `CI` обязательный job `playwright` поднимает изолированный сервер на `127.0.0.1:8000` с временными `GEOATLAS_DATA_DIR` / `DUEL_DATA_DIR` и прогоняет базовый набор (`test_landing_browser.py`, `test_navigation_browser.py`, `test_legal_browser.py`, `test_help_browser.py`).
- После `git push origin main` контроль выполнения обоих workflow выполняется командой:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/watch_ci.ps1 -Sha <commit-sha>
```
