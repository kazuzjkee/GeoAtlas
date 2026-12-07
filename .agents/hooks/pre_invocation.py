"""PreInvocation hook: emit short targeted reminders only on risk keywords without context bloat."""
from __future__ import annotations

import json
import re
import sys

_RISK_RULES = [
    (
        re.compile(r"\b(production|prod|deploy|portainer|ghcr|watchtower)\b|деплой|прод", re.I),
        "Не разворачивайте production автоматически и не изменяйте volume geoatlas_data.",
    ),
    (
        re.compile(r"\b(worktree|checkout\s+-b|switch\s+-c|branch)\b|ветк|worktree", re.I),
        "Работайте только в ветке main; не создавайте дополнительные ветки или worktree.",
    ),
    (
        re.compile(r"\b(geoatlas_data|sqlite|\.db)\b|база\s+данн", re.I),
        "Не используйте рабочую БД в тестах; задавайте временные GEOATLAS_DATA_DIR и DUEL_DATA_DIR.",
    ),
    (
        re.compile(r"(?:\.env\b|secret|token|password|apikey|api_key)|секрет|парол|токен", re.I),
        "Не читайте .env/ключи и не выводите значения секретов в логи, код или отчёты.",
    ),
    (
        re.compile(r"\b(hydrosheds|hydrology_enabled|russia_map|gadm|russia)\b|росси|гидролог", re.I),
        "Не включайте отключённые регионы (Россия/экспериментальные) и ограниченные лицензиями ресурсы (HydroSHEDS/GADM).",
    ),
    (
        re.compile(r"/swarm\b", re.I),
        "Для /swarm разделяйте зоны файлов и используйте workspace: 'inherit'; только Orchestrator делает commit и push.",
    ),
]


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        print("{}")
        return

    # Inject at most once per turn (invocationNum == 1) and never repeat boilerplate when irrelevant.
    if int(payload.get("invocationNum") or 0) != 1:
        print("{}")
        return

    prompt = str(payload.get("lastUserInput") or "")
    if not prompt.strip():
        print("{}")
        return

    notes: list[str] = []
    for pattern, reminder in _RISK_RULES:
        if pattern.search(prompt):
            notes.append(reminder)
        if len(notes) >= 3:
            break

    if not notes:
        print("{}")
        return

    out = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "[GeoAtlas Guard Reminder] " + " ".join(notes),
                }
            }
        ]
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
