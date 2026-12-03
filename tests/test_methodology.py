"""Tests for /methodology, schema_migrations idempotency, and synthetic SQLite backup/restore."""
from __future__ import annotations

from fastapi.testclient import TestClient

import backup_service
import db
import server


def test_methodology_page_and_api():
    client = TestClient(server.app)
    page = client.get("/methodology")
    assert page.status_code == 200
    assert "Источники данных и методология" in page.text

    api = client.get("/api/methodology")
    assert api.status_code == 200
    data = api.json()
    ids = {d.get("id") for d in data["datasets"]}
    assert "copernicus_dem_glo30" in ids
    assert "terrain_morphometry" in ids
    assert "topographic_contours" in ids
    assert any("DSM" in a["name"] for a in data["algorithms"])


def test_schema_migrations_and_synthetic_backup_restore(tmp_path, monkeypatch):
    data_dir = tmp_path / "db_mig"
    data_dir.mkdir()
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))

    db.init_db()
    db.init_db()  # idempotent re-run
    with db._conn() as conn:
        rows = conn.execute("SELECT version, name FROM schema_migrations").fetchall()
        assert len(rows) >= 1 and rows[0]["version"] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

    backup_dir = data_dir / "backups"
    backup_dir.mkdir(exist_ok=True)
    bfile = backup_service.create_backup(db.DB_FILE, retention_days=7)
    assert backup_service.verify_integrity(bfile)
    assert backup_service.verify_restore(bfile)
