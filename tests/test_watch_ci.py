"""Mocked HTTP API tests for scripts/watch_ci.ps1."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import threading

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
WATCH_CI = REPO_ROOT / "scripts" / "watch_ci.ps1"


def _ps_exe() -> str:
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        pytest.skip("PowerShell not available in environment")
    return exe


def _serve_mock(routes_fn):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            code, payload = routes_fn(self.path)
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


def _run_watcher(port: int, tmp_path: Path, extra_args=None):
    state_file = tmp_path / "watch_state.json"
    cmd = [
        _ps_exe(),
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(WATCH_CI),
        "-Sha",
        "deadbeef1234567890",
        "-Repo",
        "kazuzjkee/GeoAtlas",
        "-ApiBaseUrl",
        f"http://127.0.0.1:{port}",
        "-StateFile",
        str(state_file),
        "-TimeoutMinutes",
        "1",
        "-IntervalSeconds",
        "1",
        "-AppearanceGraceSeconds",
        "2",
    ] + (extra_args or [])
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    return proc, state_file


def test_watch_ci_delayed_pending_to_success_and_state_file(tmp_path):
    calls = {"runs": 0}

    def route(path):
        calls["runs"] += 1
        if calls["runs"] == 1:
            # First poll: transient 502 error handled gracefully
            return 502, {"message": "bad gateway"}
        if calls["runs"] == 2:
            # Second poll: delayed workflow creation (only CI appeared)
            return 200, {
                "workflow_runs": [
                    {"id": 101, "name": "CI", "status": "in_progress", "conclusion": None, "html_url": "https://gh/101"}
                ]
            }
        # Final poll: both workflows completed successfully
        return 200, {
            "workflow_runs": [
                {"id": 101, "name": "CI", "status": "completed", "conclusion": "success", "html_url": "https://gh/101"},
                {"id": 102, "name": "Build and Publish Docker Image", "status": "completed", "conclusion": "success", "html_url": "https://gh/102"},
            ]
        }

    srv = _serve_mock(route)
    try:
        proc, state_file = _run_watcher(srv.server_port, tmp_path)
    finally:
        srv.shutdown()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "WORKFLOW PASSED: CI" in proc.stdout
    assert "https://gh/102" in proc.stdout
    saved = json.loads(state_file.read_text(encoding="utf-8-sig"))
    assert saved["sha"] == "deadbeef1234567890"
    assert saved["status"] == "success"
    assert len(saved["runs"]) == 2


def test_watch_ci_failure_prints_failed_steps_and_nonzero_exit(tmp_path):
    def route(path):
        if "/jobs" in path:
            return 200, {
                "jobs": [
                    {
                        "name": "test-suite",
                        "conclusion": "failure",
                        "steps": [
                            {"name": "Install deps", "conclusion": "success"},
                            {"name": "Run pytest", "conclusion": "failure"},
                        ],
                    }
                ]
            }
        return 200, {
            "workflow_runs": [
                {"id": 201, "name": "CI", "status": "completed", "conclusion": "failure", "html_url": "https://gh/201"},
                {"id": 202, "name": "Build and Publish Docker Image", "status": "completed", "conclusion": "success", "html_url": "https://gh/202"},
            ]
        }

    srv = _serve_mock(route)
    try:
        proc, state_file = _run_watcher(srv.server_port, tmp_path)
    finally:
        srv.shutdown()

    assert proc.returncode != 0
    assert "WORKFLOW UNHEALTHY: CI status=completed conclusion=failure" in proc.stdout
    assert "Run pytest [failure]" in proc.stdout
    saved = json.loads(state_file.read_text(encoding="utf-8-sig"))
    assert saved["status"] == "failed"


def test_watch_ci_cancelled_or_skipped_is_rejected(tmp_path):
    def route(path):
        if "/jobs" in path:
            return 200, {"jobs": []}
        return 200, {
            "workflow_runs": [
                {"id": 301, "name": "CI", "status": "completed", "conclusion": "cancelled", "html_url": "https://gh/301"},
                {"id": 302, "name": "Build and Publish Docker Image", "status": "completed", "conclusion": "skipped", "html_url": "https://gh/302"},
            ]
        }

    srv = _serve_mock(route)
    try:
        proc, _ = _run_watcher(srv.server_port, tmp_path)
    finally:
        srv.shutdown()

    assert proc.returncode != 0
    assert "conclusion=cancelled" in proc.stdout
    assert "conclusion=skipped" in proc.stdout
