"""Unit, migration, security, RBAC, versioning, and progress tests for GeoAtlas 3.0 Atlases."""
from __future__ import annotations

import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import atlas_store
import backup_service
import db
import server


@pytest.fixture
def atlas_db(tmp_path, monkeypatch):
    data_dir = tmp_path / "atlas_data"
    data_dir.mkdir()
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    db.init_db()
    with db._conn() as conn:
        now = time.time()
        conn.executemany(
            "INSERT INTO users(id, email, full_name, role, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            [
                (101, "t1@sfedu.test", "Преподаватель Первый", "teacher", now, now),
                (102, "t2@sfedu.test", "Преподаватель Второй", "teacher", now, now),
                (201, "s1@sfedu.test", "Студент Один", "student", now, now),
                (202, "s2@sfedu.test", "Студент Два", "student", now, now),
            ],
        )
        conn.commit()
    yield data_dir
    server.app.dependency_overrides.clear()


def _as_user(uid: int, role: str) -> TestClient:
    server.app.dependency_overrides[server.require_authenticated_user] = lambda: {"id": uid, "role": role, "full_name": f"U{uid}"}
    server.app.dependency_overrides[server.get_optional_current_user] = lambda: {"id": uid, "role": role, "full_name": f"U{uid}"}
    tc = TestClient(server.app)
    tc.headers.update({"Sec-Fetch-Site": "same-origin"})
    return tc


def test_v5_migration_from_v4_preserving_data_and_backup_restore(tmp_path, monkeypatch):
    db_file = tmp_path / "legacy_v4.db"
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "DB_FILE", str(db_file))
    db.init_db()
    # Roll back v5 metadata & tables cleanly to simulate upgrading an existing v4 DB
    with db._conn() as conn:
        conn.executescript(
            """
            DROP TABLE IF EXISTS edu_atlas_progress;
            DROP TABLE IF EXISTS edu_atlas_assignments;
            DROP TABLE IF EXISTS edu_atlas_versions;
            DROP TABLE IF EXISTS edu_atlases;
            DELETE FROM schema_migrations WHERE version >= 5;
            INSERT INTO users(id, email, full_name, role, created_at, updated_at)
            VALUES (77, 'keep@sfedu.test', 'Сохранённый Пользователь', 'teacher', 1000, 1000);
            """
        )
        conn.commit()

    db.init_db()
    db.init_db()  # idempotent second run
    with db._conn() as conn:
        vers = [r["version"] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
        assert vers == [v for v, _, _ in db.SCHEMA_MIGRATIONS]
        assert conn.execute("SELECT full_name FROM users WHERE id=77").fetchone()[0] == "Сохранённый Пользователь"
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

    (tmp_path / "backups").mkdir(exist_ok=True)
    bfile = backup_service.create_backup(str(db_file), retention_days=7)
    assert backup_service.verify_integrity(bfile)
    assert backup_service.verify_restore(bfile)


def test_built_in_demo_atlases_and_xss_rbac_security(atlas_db):
    anon = TestClient(server.app)
    assert anon.get("/atlases").status_code == 200
    lib = anon.get("/api/atlases").json()["atlases"]
    ids = {a["id"] for a in lib}
    assert {"demo-rostov-nature-economy", "demo-krasnodar-physical-geo"}.issubset(ids)

    rostov_v1 = anon.get("/api/atlases/demo-rostov-nature-economy/versions/1").json()
    assert len(rostov_v1["content"]["chapters"]) == 8
    krd_v1 = anon.get("/api/atlases/demo-krasnodar-physical-geo/versions/1").json()
    assert len(krd_v1["content"]["chapters"]) == 8

    # Student cannot create atlases or inject XSS/iframes
    stud = _as_user(201, "student")
    assert stud.post("/api/atlases", json={"title": "Нельзя", "region": "rostov", "chapters": []}).status_code == 403

    t1 = _as_user(101, "teacher")
    xss = t1.post(
        "/api/atlases",
        json={
            "title": "Курс <script>alert(1)</script>",
            "region": "rostov",
            "chapters": [{"id": "c1", "title": "Г1", "blocks": [{"id": "b1", "type": "text", "title": "Т", "body": "ok"}]}],
        },
    )
    assert xss.status_code == 400
    js_url = t1.post(
        "/api/atlases",
        json={
            "title": "Нормальный курс",
            "region": "rostov",
            "chapters": [{"id": "c1", "title": "Г1", "blocks": [{"id": "b1", "type": "text", "title": "javascript:alert(1)", "body": "ok"}]}],
        },
    )
    assert js_url.status_code == 400

    # Student owns lab project #1; teacher 101 cannot embed it
    p = db.create_lab_project(201, "Личный проект студента", "", "rostov", {})
    bad_proj = t1.post(
        "/api/atlases",
        json={
            "title": "Чужой проект",
            "region": "rostov",
            "chapters": [{"id": "c1", "title": "Г1", "blocks": [{"id": "b1", "type": "map_studio", "title": "S", "project_id": p["id"]}]}],
        },
    )
    assert bad_proj.status_code == 403


def test_atlas_lifecycle_version_immutability_assignment_and_student_isolation(atlas_db):
    t1 = _as_user(101, "teacher")
    # Create draft atlas
    created = t1.post(
        "/api/atlases",
        json={
            "title": "Полевая практика",
            "discipline": "Геоморфология",
            "region": "rostov",
            "description": "Описание",
            "goals": "Цели",
            "chapters": [
                {
                    "id": "ch1",
                    "title": "Глава 1",
                    "goal": "Изучить рельеф",
                    "sources": ["Copernicus DEM"],
                    "blocks": [{"id": "blk1", "type": "text", "title": "Введение", "body": "Исходный текст v1"}],
                },
                {
                    "id": "ch2",
                    "title": "Глава 2",
                    "goal": "Паспорт",
                    "sources": ["БДМО"],
                    "blocks": [{"id": "blk2", "type": "passport", "title": "Ростов", "region": "rostov", "oktmo": "60701000"}],
                },
            ],
        },
    )
    assert created.status_code == 200
    atlas = created.json()["atlas"]
    aid = atlas["id"]

    # Other teacher cannot edit or publish
    t2 = _as_user(102, "teacher")
    assert t2.put(f"/api/atlases/{aid}", json={"title": "Взлом", "region": "rostov", "chapters": []}).status_code == 403
    assert t2.post(f"/api/atlases/{aid}/publish", json={"visibility": "published"}).status_code == 403

    # Stale expected_rev -> 409 Conflict
    t1 = _as_user(101, "teacher")
    assert t1.put(
        f"/api/atlases/{aid}",
        json={"title": "Конфликт", "region": "rostov", "chapters": atlas["draft"]["chapters"], "expected_rev": 999},
    ).status_code == 409

    # Publish v1 as group-only
    pub = t1.post(f"/api/atlases/{aid}/publish", json={"visibility": "group"})
    assert pub.status_code == 200 and pub.json()["atlas"]["version"] == 1

    # Edit draft after publishing; v1 MUST stay immutable
    new_chs = list(atlas["draft"]["chapters"])
    new_chs[0]["blocks"][0]["body"] = "Обновлённый черновик для будущей v2"
    upd = t1.put(f"/api/atlases/{aid}", json={"title": "Полевая практика v2 draft", "region": "rostov", "chapters": new_chs})
    assert upd.status_code == 200
    v1_check = t1.get(f"/api/atlases/{aid}/versions/1").json()
    assert v1_check["content"]["chapters"][0]["blocks"][0]["body"] == "Исходный текст v1"

    # Unassigned student 202 cannot access group-only atlas
    s2 = _as_user(202, "student")
    assert s2.get(f"/api/atlases/{aid}/versions/1").status_code == 403

    # Teacher creates Education group, student 201 joins, teacher assigns atlas v1
    t1 = _as_user(101, "teacher")
    grp_id = t1.post("/api/education/groups", json={"name": "ГЕО-31", "discipline": "Геоморфология"}).json()["group"]["id"]
    token = t1.post(f"/api/education/groups/{grp_id}/invites", json={"ttl_hours": 24}).json()["invite"]["token"]
    s1 = _as_user(201, "student")
    assert s1.post("/api/education/join", json={"token": token}).status_code == 200

    t1 = _as_user(101, "teacher")
    asg = t1.post(f"/api/atlases/{aid}/assign", json={"group_id": grp_id, "atlas_version": 1, "chapter_ids": ["ch1"]})
    assert asg.status_code == 200

    # Student 201 reads v1, records viewed separately from self_completed
    s1 = _as_user(201, "student")
    mine = s1.get("/api/atlases/assigned/me").json()["assigned"]
    assert len(mine) == 1 and mine[0]["atlas_id"] == aid
    p1 = s1.put(f"/api/atlases/{aid}/versions/1/chapters/ch1/progress", json={"viewed": True}).json()["progress"]
    assert p1["viewed_at"] is not None and p1["self_completed_at"] is None
    p2 = s1.put(f"/api/atlases/{aid}/versions/1/chapters/ch1/progress", json={"viewed": True, "self_completed": True}).json()["progress"]
    assert p2["self_completed_at"] is not None

    # Teacher sees accurate group progress without student 202 leakage
    t1 = _as_user(101, "teacher")
    grp_prog = t1.get(f"/api/atlases/{aid}/progress").json()["groups"]
    assert len(grp_prog) == 1
    assert grp_prog[0]["students"][0]["viewed_chapters"] == 1
    assert grp_prog[0]["students"][0]["self_completed_chapters"] == 1

    # Concurrent progress writes on SQLite WAL
    def _write_ch(ch_id: str):
        return atlas_store.record_chapter_progress(201, aid, 1, ch_id, viewed=True, self_completed=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        res_list = list(pool.map(_write_ch, ["ch1", "ch2", "ch1", "ch2"]))
    assert len(res_list) == 4
