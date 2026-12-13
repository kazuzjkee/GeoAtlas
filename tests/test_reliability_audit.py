"""Reliability & operational resilience checks (migrations, failures, WS/HTTP duels, Docker/Compose)."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import auth_service
import db
import map_manager
import server

ROOT = Path(__file__).resolve().parents[1]


def test_dockerfile_preserves_pip_cache_and_port_healthcheck():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    pip_idx = text.index("RUN pip install --no-cache-dir -r requirements.txt")
    for arg_name in ("ARG VCS_REF", "ARG BUILD_DATE", "ARG APP_VERSION"):
        assert arg_name in text
        assert text.index(arg_name) > pip_idx, f"{arg_name} must sit after pip install to preserve layer cache"
    assert "HEALTHCHECK" in text and "PORT" in text and "/api/health" in text


def test_compose_has_init_grace_period_and_log_rotation():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "init: true" in text
    assert "stop_grace_period: 30s" in text
    assert "driver: json-file" in text
    assert "max-size:" in text
    assert "max-file:" in text
    assert "geoatlas_data:/app/data" in text
    assert "geoatlas_backups:/app/backups" in text
    assert "profiles: [backups]" in text
    if shutil.which("docker"):
        res = subprocess.run(["docker", "compose", "config", "-q"], cwd=str(ROOT), capture_output=True, text=True)
        assert res.returncode == 0, res.stderr


def test_remote_sensing_wires_page_abort_cleanup():
    js = (ROOT / "public" / "remote-sensing.js").read_text(encoding="utf-8")
    assert "pageAbort = new AbortController()" in js
    assert "pageAbort.abort()" in js
    assert "pagehide" in js


def test_migration_upgrade_from_2e3533a_or_v7_fixture_and_idempotency(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "geoatlas.db"))

    git_res = subprocess.run(
        ["git", "show", "2e3533a:db.py"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if git_res.returncode == 0 and "init_db" in git_res.stdout:
        old_path = tmp_path / "old_db_2e3533a.py"
        old_path.write_text(git_res.stdout, encoding="utf-8")
        monkeypatch.setenv("GEOATLAS_DATA_DIR", str(tmp_path))
        spec = importlib.util.spec_from_file_location("old_db_2e3533a", str(old_path))
        old_db = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(old_db)
        old_db.DATA_DIR = str(tmp_path)
        old_db.DB_FILE = str(tmp_path / "geoatlas.db")
        old_db.init_db()
    else:
        # Fallback if running in a shallow clone without commit 2e3533a: seed up to v7 then drop v8+.
        db.init_db()
        with closing(db._conn()) as conn:
            for tbl in ("stat_values", "stat_matches", "stat_indicators", "stat_sources", "stat_versions", "stat_sets", "stat_events"):
                conn.execute(f"DROP TABLE IF EXISTS {tbl}")
            conn.execute("DELETE FROM schema_migrations WHERE version >= 8")
            conn.commit()

    now = time.time()
    with closing(db._conn()) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            """INSERT INTO users (id, email, full_name, grp, password_hash, role, email_verified, created_at, updated_at)
               VALUES (101, 'rel_t@sfedu.ru', 'Teacher', 'G1', 'h1', 'teacher', 1, ?, ?),
                      (102, 'rel_s@sfedu.ru', 'Student', 'G1', 'h2', 'student', 1, ?, ?)""",
            (now, now, now, now),
        )
        conn.execute(
            "INSERT INTO edu_groups (id, owner_id, name, discipline, created_at, updated_at) VALUES ('g_rel', 101, 'GIS', 'GIS', ?, ?)",
            (now, now),
        )
        conn.execute("INSERT INTO edu_members (group_id, user_id, joined_at) VALUES ('g_rel', 102, ?)", (now,))
        conn.execute(
            "INSERT INTO lab_projects (id, user_id, title, region, state_json, created_at, updated_at) VALUES (55, 102, 'Lab', 'rostov', '{}', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO edu_assignments (id, group_id, current_version, status, created_at, updated_at) VALUES ('a_rel', 'g_rel', 1, 'published', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO edu_assignment_versions (assignment_id, version, specification_json, created_at) VALUES ('a_rel', 1, '{}', ?)",
            (now,),
        )
        conn.execute(
            """INSERT INTO edu_submissions (id, assignment_id, student_id, attempt, assignment_version, project_id, snapshot_json, status, submitted_at)
               VALUES ('s_rel', 'a_rel', 102, 1, 1, 55, '{}', 'submitted', ?)""",
            (now,),
        )
        conn.execute(
            """INSERT INTO results (submission_id, date, email, name, grp, quiz_type, region, mode, score, max_score, accuracy, time_spent, is_exam, verification_status, user_id, created_at)
               VALUES ('res_rel', '2026-12-13', 'rel_s@sfedu.ru', 'Student', 'G1', 'districts', 'rostov', 'study', 10, 10, 100, '10s', 0, 'verified', 102, ?)""",
            (now,),
        )
        conn.execute(
            "INSERT INTO edu_atlases (id, owner_id, is_system, title, discipline, region, draft_json, created_at, updated_at) VALUES ('atl_rel', 101, 0, 'Atl', 'GIS', 'rostov', '{}', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO user_maps (id, slug, title, status, current_version, created_at, updated_at) VALUES ('um_rel', 'map-umrel', 'Custom', 'published', 1, ?, ?)",
            (now, now),
        )
        conn.commit()

    db.init_db()
    db.init_db()  # Idempotent re-run

    with closing(db._conn()) as conn:
        versions = {int(r["version"]) for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
        assert set(range(1, 9)).issubset(versions)
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        for table in ("users", "edu_groups", "edu_submissions", "lab_projects", "results", "edu_atlases", "user_maps"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] >= 1


def test_controlled_failures_health_geodata_tiles_and_smtp(tmp_path, monkeypatch, anon_client):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "geoatlas.db"))
    db.init_db()

    assert anon_client.get("/api/health").status_code == 200

    monkeypatch.setenv("GEOATLAS_TERRAIN_DIR", str(tmp_path / "missing_terrain"))
    monkeypatch.setenv("GEOATLAS_SENTINEL_DIR", str(tmp_path / "missing_sentinel"))
    monkeypatch.setenv("GEOATLAS_HYDROLOGY_ENABLED", "0")
    assert anon_client.get("/api/terrain/rostov/metadata").status_code == 503
    assert anon_client.get("/api/remote-sensing/image?region=rostov&period=summer&mode=ndvi").status_code == 503
    assert anon_client.get("/api/hydrology/rostov/layers/basins").status_code == 503

    monkeypatch.setenv("CARTO_KEY", "")
    assert anon_client.get("/tiles/carto/voyager/0/0/0.png").status_code == 503
    monkeypatch.setenv("CARTO_KEY", "dummy-key")
    server._TILE_CACHE.clear()
    with patch("urllib.request.urlopen", side_effect=OSError("Connection refused")):
        assert anon_client.get("/tiles/carto/voyager/0/0/0.png").status_code == 502

    # SMTP unconfigured -> 503, unreachable -> 502 (without 500 traceback)
    monkeypatch.setenv("GEOATLAS_REGISTRATION_ENABLED", "true")
    monkeypatch.setenv("MAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "")
    docs = {d["doc_key"]: d for d in anon_client.get("/api/legal/documents").json()["documents"]}
    sha_key = "sha256" if "sha256" in docs["terms"] else "content_sha256"
    payload = {
        "email": "rel_smtp1@sfedu.ru",
        "full_name": "Rel SMTP",
        "password": "StrongPassword123!",
        "password_confirm": "StrongPassword123!",
        "group_num": "G1",
        "accept_terms": True,
        "terms_version": docs["terms"]["version"],
        "terms_sha256": docs["terms"][sha_key],
        "accept_pd_consent": True,
        "consent_version": docs["consent"]["version"],
        "consent_sha256": docs["consent"][sha_key],
    }
    assert anon_client.post("/api/auth/register", json=payload).status_code == 503

    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@example.test")
    payload["email"] = "rel_smtp2@sfedu.ru"
    with patch("smtplib.SMTP", side_effect=OSError("SMTP unreachable")):
        assert anon_client.post("/api/auth/register", json=payload).status_code == 502

    # Missing DB -> /api/health returns 503
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "does_not_exist.db"))
    assert anon_client.get("/api/health").status_code == 503


def test_map_manager_interrupted_upload_preserves_published_version(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "geoatlas.db"))
    db.init_db()

    features = [
        {
            "type": "Feature",
            "properties": {"code": str(i), "name": f"Mun {i}"},
            "geometry": {"type": "Polygon", "coordinates": [[[39 + i, 47], [39.1 + i, 47], [39.1 + i, 47.1], [39 + i, 47.1], [39 + i, 47]]]},
        }
        for i in (0, 1)
    ]
    draft = map_manager.create_draft(json.dumps({"type": "FeatureCollection", "features": features}).encode(), "ok.geojson", "Rel Map")
    map_manager.configure(draft["id"], 1, {"name_field": "name", "id_field": "code", "source": "S", "license": "L", "rights_confirmed": True, "legal_reviewed": True})
    map_manager.verify(draft["id"], 1)
    slug = map_manager.publish(draft["id"], 1)["slug"]

    with pytest.raises(map_manager.MapError):
        map_manager.create_draft(b"corrupt-zip-bytes", "broken.zip", "Broken", map_id=draft["id"])
    assert map_manager.get_by_slug(slug)["current_version"] == 1


def test_duel_websocket_and_http_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "geoatlas.db"))
    monkeypatch.setattr(server, "DUEL_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(server, "DUEL_ROOMS_FILE", str(tmp_path / "duel_rooms.json"))
    server.active_duel_rooms.clear()
    db.init_db()
    monkeypatch.setenv("CSRF_TRUSTED_ORIGINS", "http://testserver")

    for em, nm in (("duel_a@sfedu.ru", "Player A"), ("duel_b@sfedu.ru", "Player B")):
        db.upsert_pending_registration_user(em, nm, auth_service.hash_password("StrongPass123!"), "G1")
        db.mark_user_email_verified(em)

    c1 = TestClient(server.app, headers={"Origin": "http://testserver"})
    c2 = TestClient(server.app, headers={"Origin": "http://testserver"})
    assert c1.post("/api/auth/login", json={"email": "duel_a@sfedu.ru", "password": "StrongPass123!"}).status_code == 200
    assert c2.post("/api/auth/login", json={"email": "duel_b@sfedu.ru", "password": "StrongPass123!"}).status_code == 200

    cr = c1.post("/api/duel/create", json={"mode": "center", "region": "rostov", "host_name": "Player A"}).json()
    rid, p1_id = cr["room_id"], cr["player_id"]
    jn = c2.post("/api/duel/join", json={"room_id": rid, "player_name": "Player B"}).json()
    p2_id = jn["player_id"]

    assert c1.post(f"/api/duel/action/{rid}", json={"player_id": p1_id, "action": "ready", "payload": {"ready": True}}).status_code == 200
    r2 = c2.post(f"/api/duel/action/{rid}", json={"player_id": p2_id, "action": "ready", "payload": {"ready": True}})
    assert r2.status_code == 200
    assert r2.json()["room"]["status"] == "playing"
    assert c1.get(f"/api/duel/state/{rid}?player_id={p1_id}").status_code == 200

    with c1.websocket_connect(f"/ws/duel/{rid}/{p1_id}") as ws:
        assert ws.receive_json()["type"] == "player_connected"
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
        ws.send_json({"type": "surrender"})
        over = ws.receive_json()
        assert over["type"] == "game_over"
        assert over["room"]["status"] == "finished"
