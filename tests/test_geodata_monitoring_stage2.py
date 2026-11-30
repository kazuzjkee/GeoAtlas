import sqlite3

import auth_service
import db
import geodata_catalog
import server
import worldcover


def test_health_checks_the_actual_worldcover_archive_and_region_mask(tmp_path, monkeypatch):
    real = worldcover.archive_health()
    assert real["ok"] is True
    assert real["regions"] == ["rostov", "krasnodar"]
    assert real["years"] == ["2020", "2021"]
    assert server._collect_geodata_health_summary()["worldcover_mbtiles_ok"] is True
    catalog_entry = next(item for item in geodata_catalog.get_geodata_catalog() if item["id"] == "esa_worldcover_10m")
    assert catalog_entry["raster_artifact"] == "public/maps/worldcover_tiles.mbtiles"
    assert catalog_entry["raster_status"] == "verified"

    bad_archive = tmp_path / "worldcover_tiles.mbtiles"
    bad_archive.write_bytes(b"not an SQLite archive")
    monkeypatch.setattr(worldcover, "TILE_DB", bad_archive)
    bad = server._collect_geodata_health_summary()
    assert bad["worldcover_mbtiles_ok"] is False
    assert "schema" in bad["worldcover_mbtiles_reason"].lower() or bad["worldcover_mbtiles_reason"]


def test_backup_files_are_not_equated_with_configured_and_integrity_is_explicit(tmp_path, monkeypatch, client, auth_headers):
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "stage2.db"))
    db.init_db()
    conn = db._conn()
    try:
        conn.execute(
            "INSERT INTO teachers (teacher_id, username, password_hash, full_name, organization, department, role) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("stage2-admin", "admin", auth_service.hash_password("admin"), "Test Admin", "Test", "Test", "admin"),
        )
        conn.commit()
    finally:
        conn.close()

    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    backup_path = backup_dir / "backup.db"
    with sqlite3.connect(db.DB_FILE) as source, sqlite3.connect(backup_path) as target:
        source.backup(target)
    response = client.get("/api/admin/system-health?run_quick_check=true", headers=auth_headers)
    assert response.status_code == 200
    state = response.json()
    assert state["backups_configured"] is False
    assert state["backup_mechanism_status"] == "not_verified"
    assert state["backups_detected"] == 1
    assert state["backup_integrity_status"] == "pass"
    assert state["last_restore_verified_at"] is None

    backup_path.write_bytes(b"broken backup")
    damaged = client.get("/api/admin/system-health?run_quick_check=true", headers=auth_headers).json()
    assert damaged["backup_integrity_status"] == "fail"
