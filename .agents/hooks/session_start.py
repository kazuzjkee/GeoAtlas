"""SessionStart hook: inject concise GeoAtlas workspace context and active checkpoint."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys


def _repo_root(payload: dict) -> Path:
    for raw in payload.get("workspacePaths") or []:
        p = Path(raw)
        if p.exists():
            return p
    return Path(__file__).resolve().parents[2]


def _git(root: Path, *args: str) -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        payload = {}

    root = _repo_root(payload)
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD") or "unknown"
    head = _git(root, "log", "-1", "--oneline") or "unknown"
    dirty = [line for line in _git(root, "status", "--short").splitlines() if line.strip()]

    lines = [
        "[GeoAtlas SessionStart]",
        f"Git: branch={branch}, HEAD={head}, uncommitted={len(dirty)}.",
        "Rules: read/follow AGENTS.md (main only, no worktrees/branches, no secrets/.env, no prod auto-deploy, protect geoatlas_data SQLite, Python 3.11.x for tests).",
    ]
    if branch != "main" and branch != "unknown":
        lines.append(f"WARNING: active branch is '{branch}', switch back to 'main' before coding.")

    ckpt = root / "docs" / "development" / "checkpoint.md"
    if ckpt.is_file():
        text = ckpt.read_text(encoding="utf-8", errors="replace").strip()
        if len(text) > 1600:
            text = text[:1600].rsplit("\n", 1)[0] + "\n... [truncated; read docs/development/checkpoint.md]"
        lines.append(f"Checkpoint (docs/development/checkpoint.md):\n{text}")

    out = {"injectSteps": [{"systemMessage": {"systemMessage": "\n".join(lines)}}]}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
