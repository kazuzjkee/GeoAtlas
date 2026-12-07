"""Safe validation of Antigravity .agents/hooks.json schema and hook scripts."""

import json
import os
from pathlib import Path
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = REPO_ROOT / ".agents"
HOOKS_JSON = AGENTS_DIR / "hooks.json"


def _run_hook(rel_cmd: str, payload: dict) -> dict:
    proc = subprocess.run(
        ["cmd", "/c", rel_cmd] if os.name == "nt" else ["sh", "-c", rel_cmd],
        cwd=str(AGENTS_DIR),
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert proc.returncode == 0, f"{rel_cmd} failed ({proc.returncode}): {proc.stderr}"
    return json.loads(proc.stdout.strip() or "{}")


def test_hooks_json_schema_and_script_paths():
    data = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    cfg = data["geoatlas-workflow"]
    assert set(["SessionStart", "PreInvocation", "PreToolUse"]).issubset(cfg.keys())

    assert cfg["SessionStart"][0]["command"].startswith("python ")
    assert (AGENTS_DIR / "hooks" / "session_start.py").is_file()
    assert (AGENTS_DIR / "hooks" / "pre_invocation.py").is_file()
    assert (AGENTS_DIR / "hooks" / "pre_tool_use.py").is_file()

    ptu = cfg["PreToolUse"][0]
    assert "run_command" in ptu["matcher"]
    assert "read_file" in ptu["matcher"]
    assert ptu["hooks"][0]["type"] == "command"


def test_session_start_injects_git_and_checkpoint():
    res = _run_hook(
        "python hooks/session_start.py",
        {"hookEventName": "SessionStart", "workspacePaths": [str(REPO_ROOT)]},
    )
    steps = res.get("injectSteps") or []
    assert len(steps) == 1
    msg = steps[0]["systemMessage"]["systemMessage"]
    assert "[GeoAtlas SessionStart]" in msg
    assert "AGENTS.md" in msg
    assert "Checkpoint" in msg


def test_pre_invocation_targeted_and_non_bloating():
    # Subsequent invocations within a turn must not repeat reminders.
    later = _run_hook(
        "python hooks/pre_invocation.py",
        {"hookEventName": "PreInvocation", "invocationNum": 2, "lastUserInput": "deploy to production"},
    )
    assert later == {}

    # Normal requests without risk keywords must stay silent.
    benign = _run_hook(
        "python hooks/pre_invocation.py",
        {"hookEventName": "PreInvocation", "invocationNum": 1, "lastUserInput": "Fix legend font color in CSS"},
    )
    assert benign == {}

    # Risk keywords trigger a compact targeted reminder on first invocation.
    risky = _run_hook(
        "python hooks/pre_invocation.py",
        {"hookEventName": "PreInvocation", "invocationNum": 1, "lastUserInput": "Check production deploy and .env"},
    )
    msg = risky["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "production" in msg and ".env" in msg
    assert len(msg) < 500


def test_pre_tool_use_guards_and_allows_standard_checks():
    def call(name: str, args: dict) -> dict:
        return _run_hook(
            "python hooks/pre_tool_use.py",
            {"hookEventName": "PreToolUse", "toolCall": {"id": "t1", "name": name, "args": args}},
        )

    # Blocked destructive git, worktree, branch, volume, DB, and secrets operations
    for bad_cmd in (
        "git reset --hard HEAD~1",
        "git clean -fdx",
        "git push --force origin main",
        "git worktree add ../wt",
        "git checkout -b feature/test",
        "docker compose down -v",
        "Remove-Item -Recurse -Force geoatlas_data",
        "Get-Content .env",
    ):
        res = call("run_command", {"CommandLine": bad_cmd})
        assert res["decision"] == "deny", (bad_cmd, res)

    assert call("read_file", {"Path": str(REPO_ROOT / ".env")})["decision"] == "deny"
    assert call("read_file", {"Path": str(REPO_ROOT / "geoatlas_data" / "geoatlas.db")})["decision"] == "deny"

    # Production deploy commands ask for confirmation
    assert call("run_command", {"CommandLine": "docker compose up -d"})["decision"] == "ask"

    # Standard local checks, safe docs, and main commits/pushes are allowed without friction
    for ok_cmd in (
        "python -m pytest -v --tb=short",
        "node --check public/analytics.js",
        "git status --short --branch",
        "git diff --check",
        "git commit -m \"feat: update docs\"",
        "git push origin main",
        "docker compose config -q",
        "python scripts/check_geodata_quality.py",
    ):
        res = call("run_command", {"CommandLine": ok_cmd})
        assert res["decision"] == "allow", (ok_cmd, res)

    assert call("read_file", {"Path": str(REPO_ROOT / ".env.example")})["decision"] == "allow"
    assert call("edit_file", {"Path": str(REPO_ROOT / "docs" / "development" / "checkpoint.md")})["decision"] == "allow"
