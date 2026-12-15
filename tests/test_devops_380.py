"""Targeted DevOps, CI/CD, and container hardening tests for GeoAtlas 3.8.0."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import sys
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_docs  # noqa: E402
import entrypoint_check  # noqa: E402
import migrate_volume_permissions as mvp  # noqa: E402


def test_check_docs_classification_excludes_runtime_and_test_files():
    assert check_docs.is_docs_only(["README.md", "docs/ci-cd.md", "docs/operations.md"]) is True
    assert check_docs.is_docs_only(["docs/screenshots/landing.png", "docs/diploma/intro.md"]) is True

    assert check_docs.is_docs_only([]) is False
    assert check_docs.is_docs_only(["docs/imports/mun-demography/rostov.csv"]) is False
    assert check_docs.is_docs_only(["help_center.py"]) is False
    assert check_docs.is_docs_only(["public/nav.js"]) is False
    assert check_docs.is_docs_only(["README.md", "server.py"]) is False
    assert check_docs.is_docs_only(["README.md", "Dockerfile"]) is False
    assert check_docs.is_docs_only([".github/workflows/ci.yml"]) is False


def test_check_docs_detects_broken_links_unclosed_fences_and_secrets(tmp_path):
    bad = tmp_path / "broken.md"
    bad.write_text(
        "# Broken\n"
        "[missing](does_not_exist.md)\n"
        "-----BEGIN PRIVATE KEY-----\n"
        "```bash\n"
        "echo unclosed\n",
        encoding="utf-8",
    )
    errors = check_docs.check_markdown_file(bad, root=tmp_path)
    joined = "\n".join(errors)
    assert "broken relative link" in joined
    assert "potential secret pattern" in joined
    assert "unclosed fenced code block" in joined


def test_check_docs_passes_on_repository():
    errors = check_docs.check_all_docs(ROOT)
    assert errors == [], errors


def test_entrypoint_check_passes_on_writable_dirs_and_fails_closed_77(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    backup_dir = tmp_path / "backups"
    tmp_dir = tmp_path / "tmp"
    for d in (data_dir, backup_dir, tmp_dir):
        d.mkdir()

    assert entrypoint_check.check_runtime_paths(data_dir, data_dir, backup_dir, tmp_dir) == []

    missing_dir = tmp_path / "missing_data"
    issues = entrypoint_check.check_runtime_paths(missing_dir, missing_dir, None, tmp_dir)
    assert issues

    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(missing_dir))
    monkeypatch.setenv("DUEL_DATA_DIR", str(missing_dir))
    assert entrypoint_check.main() == 77


def test_entrypoint_check_rejects_unwritable_existing_db(tmp_path):
    data_dir = tmp_path / "data"
    tmp_dir = tmp_path / "tmp"
    data_dir.mkdir()
    tmp_dir.mkdir()
    db_file = data_dir / "geoatlas.db"
    db_file.write_bytes(b"sqlite")

    real_open = Path.open

    def deny_db_open(self, mode="r", *args, **kwargs):
        if self == db_file and "r+b" in mode:
            raise PermissionError("Permission denied")
        return real_open(self, mode, *args, **kwargs)

    with patch.object(Path, "open", deny_db_open):
        issues = entrypoint_check.check_runtime_paths(data_dir, data_dir, None, tmp_dir)
    assert any("geoatlas.db" in msg for msg in issues)


def test_migrate_volume_permissions_rejects_app_and_canonical_violations(tmp_path):
    with pytest.raises(mvp.MigrationSafetyError):
        mvp.validate_target_root(Path("/app"), allow_custom_root=True)
    with pytest.raises(mvp.MigrationSafetyError):
        mvp.validate_target_root(Path("/app/public"), allow_custom_root=True)
    with pytest.raises(mvp.MigrationSafetyError):
        mvp.validate_target_root(Path("/app/scripts"), allow_custom_root=True)
    with pytest.raises(mvp.MigrationSafetyError):
        mvp.validate_target_root(tmp_path, allow_custom_root=False)


def test_migrate_volume_permissions_rejects_symlinks_and_special_files(tmp_path):
    target = tmp_path / "vol"
    target.mkdir()
    bad_file = target / "sneaky"
    bad_file.write_text("x", encoding="utf-8")

    real_lstat = os.lstat

    def fake_symlink_lstat(path):
        st = real_lstat(path)
        if Path(path) == bad_file:
            return os.stat_result((stat.S_IFLNK | 0o777, *st[1:]))
        return st

    with patch("os.lstat", side_effect=fake_symlink_lstat):
        with pytest.raises(mvp.MigrationSafetyError, match="symlink"):
            mvp.migrate_directory(target, allow_custom_root=True, apply_chown=False)

    def fake_fifo_lstat(path):
        st = real_lstat(path)
        if Path(path) == bad_file:
            return os.stat_result((stat.S_IFIFO | 0o600, *st[1:]))
        return st

    with patch("os.lstat", side_effect=fake_fifo_lstat):
        with pytest.raises(mvp.MigrationSafetyError, match="special file"):
            mvp.migrate_directory(target, allow_custom_root=True, apply_chown=False)


def test_migrate_volume_permissions_applies_strict_modes_and_dry_run(tmp_path):
    target = tmp_path / "vol"
    sub = target / "user_maps"
    sub.mkdir(parents=True)
    db_file = target / "geoatlas.db"
    db_file.write_bytes(b"db")

    assert mvp.DIR_MODE == 0o750
    assert mvp.FILE_MODE == 0o640

    summary_dry = mvp.migrate_directory(target, dry_run=True, allow_custom_root=True, apply_chown=False)
    assert summary_dry == {"directories": 2, "files": 1}

    chmod_calls: list[tuple[Path, int]] = []
    real_chmod = os.chmod

    def record_chmod(path, mode):
        chmod_calls.append((Path(path), mode))
        real_chmod(path, mode)

    with patch("os.chmod", side_effect=record_chmod):
        summary = mvp.migrate_directory(target, dry_run=False, allow_custom_root=True, apply_chown=False)
    assert summary == {"directories": 2, "files": 1}
    assert all(mode != 0o777 for _, mode in chmod_calls)
    assert any(p == target and mode == 0o750 for p, mode in chmod_calls)
    assert any(p == db_file and mode == 0o640 for p, mode in chmod_calls)


def test_dockerfile_and_compose_hardening_and_pinned_requirements():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "10001" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert "PYTHONDONTWRITEBYTECODE=1" in dockerfile
    assert "entrypoint_check.py" in dockerfile
    assert "APP_VERSION=4.1.1" in dockerfile

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "read_only: true" in compose
    assert "/tmp:rw,noexec,nosuid,size=256m" in compose
    assert "no-new-privileges:true" in compose
    assert "cap_drop:" in compose
    assert "- ALL" in compose

    req_lines = [
        line.strip()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(req_lines) >= 14
    for line in req_lines:
        assert "==" in line, f"Unpinned dependency in requirements.txt: {line}"


def test_workflows_single_build_docs_fast_path_and_playwright():
    ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    pub_text = (ROOT / ".github" / "workflows" / "docker-publish.yml").read_text(encoding="utf-8")
    ext_text = (ROOT / ".github" / "workflows" / "browser-extended.yml").read_text(encoding="utf-8")
    fresh_text = (ROOT / ".github" / "workflows" / "data-freshness.yml").read_text(encoding="utf-8")

    # Preserve exact workflow names for watch_ci.ps1
    assert "name: CI" in ci_text
    assert "name: Build and Publish Docker Image" in pub_text

    # No paths-ignore hanging required checks
    assert "paths-ignore" not in ci_text
    assert "paths-ignore" not in pub_text

    # CI has classify, docs-check, mandatory playwright, ci-gate, and PR-only docker smoke
    assert "classify:" in ci_text
    assert "docs-check:" in ci_text
    assert "playwright:" in ci_text
    assert "ci-gate:" in ci_text
    assert "github.event_name == 'pull_request'" in ci_text

    # docker-publish has least-privilege permissions, concurrency, sentinel cache, single-build & :main guard
    assert "contents: read" in pub_text
    assert "packages: write" in pub_text
    assert "contents: write" not in pub_text
    assert "cancel-in-progress: false" in pub_text
    assert "geodata/sentinel" in pub_text
    assert "load: true" in pub_text
    assert "push: false" in pub_text
    assert "docker_smoke.py" in pub_text
    assert "refs/heads/main" in pub_text
    assert "publish-gate:" in pub_text
    assert "actions: read" in pub_text
    assert "head_sha=$GITHUB_SHA" in pub_text and '.head_sha == $sha' in pub_text
    assert pub_text.index("Smoke test verified image ID") < pub_text.index("Require successful CI") < pub_text.index("docker push")
    for name in ("test", "playwright", "docs-check", "ci-gate"):
        assert f'"{name}"' in pub_text
    for workflow in (ci_text, ext_text):
        assert "httpx playwright" in workflow
    assert 'find("skipped")' in ci_text and "mandatory.xml" in ci_text

    # Extended browser workflow & freshness permissions
    assert "workflow_dispatch:" in ext_text
    assert "schedule:" in ext_text
    assert "contents: read" in ext_text
    assert "contents: read" in fresh_text

    # Verify operations.md drift is resolved
    ops_text = (ROOT / "docs" / "operations.md").read_text(encoding="utf-8")
    assert "--forwarded-allow-ips='*'" not in ops_text
    assert "stop_grace_period: 25s" not in ops_text
    assert "max-size: 20m" not in ops_text
    assert "migrate_volume_permissions.py" in ops_text
    assert "--require-existing-db" in ops_text
    assert "--backup-first" in ops_text
    assert "--verify-nonroot" in ops_text


def test_migrate_volume_permissions_prevalidates_all_targets_before_mutating(tmp_path):
    first = tmp_path / "data"
    second = tmp_path / "backups"
    first.mkdir()
    second.mkdir()
    (first / "geoatlas.db").write_bytes(b"placeholder")
    bad_entry = second / "bad_link"
    bad_entry.write_text("x", encoding="utf-8")

    real_lstat = os.lstat

    def fake_lstat(path):
        st = real_lstat(path)
        if Path(path) == bad_entry:
            return os.stat_result((stat.S_IFLNK | 0o777, *st[1:]))
        return st

    chmod_calls: list[Path] = []
    with patch("os.lstat", side_effect=fake_lstat), patch(
        "os.chmod", side_effect=lambda p, m: chmod_calls.append(Path(p))
    ):
        rc = mvp.main(["--allow-custom-root", "--no-chown", str(first), str(second)])

    assert rc == mvp.EXIT_SAFETY_ABORT
    assert chmod_calls == [], f"First volume must not be mutated when second fails: {chmod_calls}"


def test_migrate_volume_permissions_require_existing_db_and_backup_first(tmp_path):
    import sqlite3

    empty_data = tmp_path / "empty_data"
    backups = tmp_path / "backups"
    empty_data.mkdir()
    backups.mkdir()

    # Empty volume must abort cleanly with EXIT_MISSING_DB (3)
    rc_empty = mvp.main(["--allow-custom-root", "--no-chown", "--require-existing-db", str(empty_data), str(backups)])
    assert rc_empty == mvp.EXIT_MISSING_DB

    # Real SQLite DB passes --dry-run, --backup-first, and idempotent re-run
    real_data = tmp_path / "data"
    real_data.mkdir()
    db_file = real_data / "geoatlas.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.execute("INSERT INTO t (v) VALUES ('ok')")
    conn.commit()
    conn.close()

    rc_dry = mvp.main(["--allow-custom-root", "--no-chown", "--dry-run", "--require-existing-db", str(real_data), str(backups)])
    assert rc_dry == mvp.EXIT_OK

    rc_mig = mvp.main([
        "--allow-custom-root",
        "--no-chown",
        "--require-existing-db",
        "--backup-first",
        str(real_data),
        str(backups),
    ])
    assert rc_mig == mvp.EXIT_OK
    pre_dirs = list(backups.glob("pre-nonroot-*"))
    assert len(pre_dirs) == 1
    assert list(pre_dirs[0].glob("geoatlas-backup-*.db"))

    # Repeated invocation stays idempotent
    rc_again = mvp.main(["--allow-custom-root", "--no-chown", "--require-existing-db", str(real_data), str(backups)])
    assert rc_again == mvp.EXIT_OK
