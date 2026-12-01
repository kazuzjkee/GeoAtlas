"""Operational checks use disposable databases and never touch configured storage."""

from datetime import datetime, timedelta, timezone
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time
import pytest

import backup_service


def test_live_wal_backup_integrity_restore_and_retention(tmp_path, monkeypatch):
    source = tmp_path / "live.db"
    backups = tmp_path / "private" / "backups"
    monkeypatch.setenv("GEOATLAS_BACKUP_DIR", str(backups))
    writer = sqlite3.connect(source)
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, value TEXT)")
        writer.execute("INSERT INTO records (value) VALUES ('committed in WAL')")
        writer.commit()
        destination = backup_service.create_backup(str(source), retention_days=7)
        assert destination.is_file()
        assert backup_service.verify_integrity(destination)
        assert backup_service.verify_restore(destination)
        with closing(sqlite3.connect(destination)) as restored:
            assert restored.execute("SELECT value FROM records").fetchone()[0] == "committed in WAL"
        status = backup_service.backup_status(str(source), run_check=True)
        assert status["verified"] and status["integrity"] == "pass" and status["restore_at"]

        damaged = backups / "operator-damaged.db"
        damaged.write_bytes(b"not a SQLite database")
        assert backup_service.backup_status(str(source), run_check=True)["integrity"] == "fail"
        damaged.unlink()

        unrelated = backups / "operator-copy.bak"
        unrelated.write_bytes(b"operator data")
        assert backup_service.backup_status(str(source))["count"] == 2
        old = datetime.now(timezone.utc) - timedelta(days=10)
        os.utime(destination, (old.timestamp(), old.timestamp()))
        backup_service.create_backup(str(source), retention_days=7)
        assert not destination.exists()
        assert unrelated.read_bytes() == b"operator data"
    finally:
        writer.close()


def test_backup_rejects_bad_source_and_public_destination(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError):
        backup_service.create_backup(str(tmp_path / "missing.db"))
    monkeypatch.setenv("GEOATLAS_BACKUP_DIR", str(Path(backup_service.__file__).parent / "public" / "backups"))
    with pytest.raises(ValueError):
        backup_service.backup_directory(str(tmp_path / "live.db"))


def test_admin_health_reports_verified_copy_without_exposing_to_student(tmp_path, monkeypatch, client, anon_client, auth_headers):
    import db
    import server
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "live.db"))
    monkeypatch.setenv("GEOATLAS_BACKUP_DIR", str(tmp_path / "private" / "backups"))
    monkeypatch.setenv("GEOATLAS_APP_VERSION", "2.0.0")
    monkeypatch.setenv("GEOATLAS_GIT_COMMIT", "a" * 40)
    monkeypatch.setenv("GEOATLAS_BUILD_DATE", "2026-12-02T00:00:00Z")
    monkeypatch.setitem(server._http_metrics, "started_at", time.time() - 120)
    db.init_db()
    backup_service.create_backup(db.DB_FILE)
    response = client.get("/api/admin/system-health?run_quick_check=true", headers=auth_headers)
    assert response.status_code == 200
    status = response.json()
    assert status["app_version"] == "2.0.0"
    assert status["git_commit"] == "a" * 40
    assert status["image_build_date"] == "2026-12-02T00:00:00Z"
    assert status["app_started_at_msk"] == datetime.fromtimestamp(
        server._http_metrics["started_at"], db._moscow_tz()
    ).strftime("%Y-%m-%d %H:%M:%S")
    assert 120 <= status["uptime_seconds"] < 125
    assert status["backup_status"] == "verified_copy"
    assert status["backup_integrity_status"] == "pass"
    assert status["last_restore_verified_at"]
    assert status["backups_configured"] is False
    assert anon_client.get("/api/admin/system-health").status_code == 401
    monkeypatch.setenv("GEOATLAS_GIT_COMMIT", "unknown")
    assert client.get("/api/admin/system-health", headers=auth_headers).json()["git_commit"] is None


def test_public_readiness_checks_database(tmp_path, monkeypatch, anon_client):
    import db
    db_path = tmp_path / "missing.db"
    monkeypatch.setattr(db, "DB_FILE", str(db_path))
    response = anon_client.get("/api/health")
    assert response.status_code == 503
    assert "missing.db" not in response.text
    with closing(sqlite3.connect(db_path)) as empty:
        empty.execute("CREATE TABLE unrelated (id INTEGER)")
    assert anon_client.get("/api/health").status_code == 503
