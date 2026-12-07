"""PreToolUse hook: guard Git main workflow, production volumes, and secrets cleanly."""
from __future__ import annotations

import json
import re
import sys

_DESTRUCTIVE_GIT_PATTERNS = [
    (re.compile(r"\bgit\s+reset\s+--hard\b", re.I), "Запрещён разрушительный git reset --hard."),
    (re.compile(r"\bgit\s+clean\s+-[a-zA-Z]*[fd][a-zA-Z]*", re.I), "Запрещён разрушительный git clean -f/-d."),
    (re.compile(r"\bgit\s+push\b[^\n]*?(?:\s--force(?:-with-lease)?\b|\s-f\b)", re.I), "Запрещён force push в репозиторий."),
    (re.compile(r"\bgit\s+checkout\s+--\s+\.", re.I), "Запрещён массовый сброс рабочей директории git checkout -- ."),
    (re.compile(r"\bgit\s+worktree\s+add\b", re.I), "Запрещено создание дополнительных worktree без явного запроса."),
    (re.compile(r"\bgit\s+(?:checkout\s+-[bB]|switch\s+-[cC])\b", re.I), "Работа ведётся только в ветке main; создание веток запрещено."),
    (re.compile(r"\bgit\s+branch\s+-[dD]\b", re.I), "Удаление веток запрещено без явного указания владельца."),
]

_DESTRUCTIVE_VOLUME_PATTERNS = [
    (re.compile(r"\bdocker(?:\s+compose|\-compose)\s+down\b[^\n]*?(?:\s-v\b|--volumes\b)", re.I), "Запрещено удаление volume (docker compose down -v)."),
    (re.compile(r"\bdocker\s+volume\s+rm\b[^\n]*\bgeoatlas_data\b", re.I), "Запрещено удаление Docker volume geoatlas_data."),
    (re.compile(r"(?:\brm\s+-[a-zA-Z]*r[a-zA-Z]*\b|\bRemove-Item\b|\bdel\s+/|\brd\s+/s)[^\n]*\bgeoatlas_data\b", re.I), "Запрещено удаление каталога рабочей БД geoatlas_data."),
]

_PRODUCTION_DEPLOY_PATTERNS = [
    (re.compile(r"\bdocker(?:\s+compose|\-compose)\s+up\b", re.I), "Запуск docker compose up требует явного подтверждения владельца (запрет автодеплоя production)."),
    (re.compile(r"\bportainer\b[^\n]*\b(deploy|redeploy|update|webhook)\b", re.I), "Обновление стека Portainer требует явного подтверждения владельца."),
]

_SECRET_FILE_RE = re.compile(
    r"(?:^|[\\/])(?:\.env(?:\.(?!example\b|test\b)[^\\/\s'\"]+)?|secret_config\.json|[^\\/\s'\"]+\.(?:key|pem|pfx|p12)|(?:id_rsa|id_ed25519))$",
    re.I,
)
_SECRET_SHELL_RE = re.compile(
    r"(?:^|[\s;|&'\"\\/`])(?:\.env(?!\.example\b|\.test\b)|secret_config\.json|[^\s;|&'\"]+\.(?:key|pem))\b",
    re.I,
)
_PROD_DB_PATH_RE = re.compile(r"(?:^|[\\/])geoatlas_data(?:[\\/]|$)", re.I)


def _allow(reason: str = "") -> None:
    payload = {"decision": "allow"}
    if reason:
        payload["reason"] = reason
    print(json.dumps(payload, ensure_ascii=False))


def _deny(reason: str) -> None:
    print(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False))


def _ask(reason: str) -> None:
    print(json.dumps({"decision": "ask", "reason": reason}, ensure_ascii=False))


def _check_file_path(tool_name: str, path: str) -> None:
    norm = (path or "").strip()
    if not norm:
        _allow()
        return
    if _SECRET_FILE_RE.search(norm):
        _deny(f"Доступ к файлу секретов '{norm}' через {tool_name} заблокирован политикой GeoAtlas.")
        return
    if _PROD_DB_PATH_RE.search(norm):
        _deny(f"Прямой доступ к рабочей БД '{norm}' запрещён; используйте временные директории GEOATLAS_DATA_DIR/DUEL_DATA_DIR.")
        return
    _allow()


def _check_command(cmd: str) -> None:
    if not cmd.strip():
        _allow()
        return
    for pat, msg in _DESTRUCTIVE_GIT_PATTERNS:
        if pat.search(cmd):
            _deny(msg)
            return
    for pat, msg in _DESTRUCTIVE_VOLUME_PATTERNS:
        if pat.search(cmd):
            _deny(msg)
            return
    if _SECRET_SHELL_RE.search(cmd):
        _deny("Обращение к .env или файлам ключей в shell-команде запрещено (разрешены .env.example и .env.test).")
        return
    if re.search(r"\bgeoatlas_data\b", cmd, re.I) and not re.search(r"\.gitignore|AGENTS\.md|backup_sqlite\.py|Select-String", cmd):
        _deny("Использование рабочей директории geoatlas_data в командах заблокировано; применяйте временные каталоги или backup_sqlite.py.")
        return
    for pat, msg in _PRODUCTION_DEPLOY_PATTERNS:
        if pat.search(cmd):
            _ask(msg)
            return
    _allow()


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        _allow()
        return

    tool_call = payload.get("toolCall") or {}
    name = str(tool_call.get("name") or "")
    args = tool_call.get("args") or {}

    if name == "run_command":
        _check_command(str(args.get("CommandLine") or ""))
    elif name in ("read_file", "write_file", "edit_file"):
        _check_file_path(name, str(args.get("Path") or ""))
    else:
        _allow()


if __name__ == "__main__":
    main()
