"""Release Candidate verification tests for GeoAtlas 3.0 RC."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
from pathlib import Path
import sqlite3
import time
import zipfile

import secrets
from fastapi.testclient import TestClient
import pytest

import atlas_store
import auth_service
import backup_service
import db
import lab_engine
import server

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def rc_db(tmp_path, monkeypatch):
    data_dir = tmp_path / "rc_data"
    data_dir.mkdir()
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    db.init_db()
    with db._conn() as conn:
        now = time.time()
        conn.execute(
            "INSERT INTO users(id, email, full_name, role, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (1, "admin@sfedu.test", "Админ РК", "admin", now, now),
        )
        conn.commit()
    yield data_dir
    server.app.dependency_overrides.clear()


def test_rc_migration_idempotency_preservation_and_sqlite_backup_restore(rc_db, tmp_path, monkeypatch):
    with db._conn() as conn:
        now = time.time()
        conn.execute(
            "INSERT INTO users(id, email, full_name, role, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (2, "student@sfedu.test", "Студент РК", "student", now, now),
        )
        conn.execute(
            "INSERT INTO results(submission_id, date, email, name, quiz_type, region, score, max_score, created_at, verification_status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("sub-rc-1", "2026-12-05", "student@sfedu.test", "Студент РК", "districts", "rostov", 9, 10, now, "verified"),
        )
        conn.execute(
            "INSERT INTO lab_projects(user_id, title, description, region, state_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (2, "РК проект", "Описание", "rostov", '{"layers":[]}', now, now),
        )
        conn.execute(
            "INSERT INTO edu_groups(id, name, discipline, owner_id, archived, created_at, updated_at) VALUES (?,?,?,?,0,?,?)",
            ("grp-rc-1", "РК-301", "ГИС", 1, now, now),
        )
        conn.commit()

    atlas_store.ensure_demo_atlases()
    with db._conn() as conn:
        conn.execute("DROP TABLE edu_atlas_progress")
        conn.execute("DROP TABLE edu_atlas_assignments")
        conn.execute("DELETE FROM schema_migrations WHERE version IN (2, 4, 5)")
        conn.commit()

    db.init_db()
    db.init_db()

    with db._conn() as conn:
        assert [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")] == [
            v for v, _, _ in db.SCHEMA_MIGRATIONS
        ]
        assert conn.execute("SELECT COUNT(*) FROM results WHERE email='student@sfedu.test'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM lab_projects WHERE title='РК проект'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM edu_groups WHERE name='РК-301'").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM edu_atlases WHERE is_system=1").fetchone()[0] == 2

    backup_dir = tmp_path / "rc_backups"
    monkeypatch.setenv("GEOATLAS_BACKUP_DIR", str(backup_dir))
    backup_file = backup_service.create_backup(db.DB_FILE)
    assert backup_file.is_file()
    assert backup_service.verify_restore(backup_file) is True
    restored = tmp_path / "restored.db"
    src = sqlite3.connect(backup_file)
    dst = sqlite3.connect(restored)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    chk = sqlite3.connect(restored)
    try:
        assert chk.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert chk.execute("SELECT COUNT(*) FROM edu_atlases WHERE is_system=1").fetchone()[0] == 2
        assert chk.execute("SELECT COUNT(*) FROM lab_projects WHERE title='РК проект'").fetchone()[0] == 1
        assert chk.execute("SELECT COUNT(*) FROM edu_groups WHERE name='РК-301'").fetchone()[0] == 1
    finally:
        chk.close()


def test_rc_security_proxy_zip_upload_and_gadm_surface(rc_db, monkeypatch):
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "--forwarded-allow-ips='*'" not in dockerfile
    assert "FORWARDED_ALLOW_IPS" in dockerfile

    index_html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert "GADM" not in index_html

    server.app.dependency_overrides[server.check_strict_admin] = lambda: {"id": 1, "role": "admin", "full_name": "Admin"}
    client = TestClient(server.app)

    # Zip bomb (> 200 files) rejected before extraction
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for idx in range(205):
            zf.writestr(f"f_{idx}.txt", "x")
    resp_many = client.post("/api/upload-map", files={"file": ("many.zip", buf.getvalue(), "application/zip")}, data={"region_name":"Тест"})
    assert resp_many.status_code == 400

    # Oversized archive (> 50 MB) rejected with 413
    oversized = b"PK\x05\x06" + b"\x00" * (50 * 1024 * 1024 + 100)
    resp_big = client.post("/api/upload-map", files={"file": ("big.zip", oversized, "application/zip")}, data={"region_name":"Тест"})
    assert resp_big.status_code == 413

    # Disabled Russia / GADM endpoints remain blocked for authenticated users (and never exposed to anonymous users)
    server.app.dependency_overrides.clear()
    monkeypatch.setattr(auth_service, "_CACHED_PEPPER", None)
    tok = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(tok, "session"), 1)
    authed = TestClient(server.app)
    authed.cookies.set(server.SESSION_COOKIE_NAME, tok)
    assert authed.get("/map/russia").status_code == 503
    assert authed.get("/public/maps/russia_quiz_map.html").status_code == 503
    assert authed.get("/api/region/russia/context").status_code == 503


def test_rc_concurrent_atlas_reads_and_cached_lab_analysis(rc_db):
    atlas_store.ensure_demo_atlases()

    def read_worker(_: int) -> int:
        return len(atlas_store.list_library(None))

    with ThreadPoolExecutor(max_workers=12) as pool:
        counts = list(pool.map(read_worker, range(36)))
    assert all(c >= 2 for c in counts)

    bundle = server._load_analytics_region_bundle("rostov")
    sample_poly = {
        "type": "Polygon",
        "coordinates": [[[39.68, 47.20], [39.75, 47.20], [39.75, 47.26], [39.68, 47.26], [39.68, 47.20]]],
    }
    first = lab_engine.analyze_territory("rostov", sample_poly, bundle, ROOT / "public" / "maps" / "worldcover_tiles.mbtiles")
    second = lab_engine.analyze_territory("rostov", sample_poly, bundle, ROOT / "public" / "maps" / "worldcover_tiles.mbtiles")
    assert first["area_km2"] > 0
    assert first["intersected_municipalities"] == second["intersected_municipalities"]
    assert first["nearest_settlements"] == second["nearest_settlements"]
    assert first["nearest_centers"] == second["nearest_centers"]
