"""Private profile history and migration on disposable SQLite only."""
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from fastapi.testclient import TestClient

import auth_service
import db
import personal_workspace
import server


def login(uid):
    client = TestClient(server.app)
    token = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token, "session"), uid)
    client.headers.update({"Sec-Fetch-Site": "same-origin"})
    client.cookies.set(server.SESSION_COOKIE_NAME, token)
    return client


def account(role="student"):
    with closing(db._conn()) as conn, conn:
        return conn.execute("""INSERT INTO users(email,full_name,role,created_at,updated_at)
            VALUES(?,?,?,?,?)""", (secrets.token_hex(8) + "@example.test", "Пользователь", role,
                                    time.time(), time.time())).lastrowid


def attempts(uid):
    with closing(db._conn()) as conn, conn:
        for i in range(5):
            conn.execute("""INSERT INTO practice_attempts
                (submission_id,user_id,task_id,task_type,region,is_correct,created_at)
                VALUES(?,?,?,?,?,?,?)""", (secrets.token_hex(12), uid, str(i), "nomenclature",
                                           "rostov", 1, 1700000000 + i))


def test_profile_route_and_privacy(anon_client):
    assert anon_client.get("/profile", follow_redirects=False).headers["location"].startswith("/login?")
    assert anon_client.get("/api/profile").status_code == 401
    for role in ("student", "teacher", "admin", "dean"):
        client = login(account(role))
        assert client.get("/?open_profile=1", follow_redirects=False).headers["location"] == "/profile"
        assert client.get("/profile").status_code == 200
        response = client.get("/api/profile")
        assert "no-store" in response.headers["cache-control"]
        data = response.json()
        assert data["account"]["role"] == role
        assert data["practice"]["answers"] == 0 and data["tests"]["best"] is None
        assert not any(a["earned_at"] for a in data["achievements"])
        assert client.get("/api/profile?user_id=1").status_code == 403
        assert client.post("/api/profile", json={"achievement_id": "first_steps"}).status_code in (403, 405)


def test_concurrent_awards_relogin_and_scope():
    uid = account()
    attempts(uid)
    db.create_lab_project(uid, "Свой проект", "", "rostov", {"studio": {"version": 1}})
    with ThreadPoolExecutor(max_workers=5) as pool:
        copies = list(pool.map(personal_workspace.workspace, [uid] * 5))
    data = login(uid).get("/api/profile").json()
    assert all(c["achievements"] == data["achievements"] for c in copies)
    assert data["practice"]["correct"] == 5
    assert data["projects"][0]["module"] == "studio"
    assert {a["id"]: a["earned_at"] for a in data["achievements"] if a["earned_at"]} == {
        "first_steps": 1700000004, "don_master": 1700000004}
    other = login(account()).get("/api/profile").json()
    assert not other["projects"] and not other["practice"]["recent"]
    assert not any(a["earned_at"] for a in other["achievements"])
    with db._read_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM user_achievements WHERE user_id=?", (uid,)).fetchone()[0] == 2


def test_repeated_task_and_client_score_do_not_unlock():
    uid = account()
    attempts(uid)
    with closing(db._conn()) as conn, conn:
        conn.execute("UPDATE practice_attempts SET task_id='same' WHERE user_id=?", (uid,))
        conn.execute("""INSERT INTO results(user_id,submission_id,score,max_score,quiz_type,accuracy,
            verification_status,is_exam,violations,created_at,region)
            VALUES(?,?,10,10,'river',100,'practice_unverified',1,0,?, 'rostov')""",
            (uid, secrets.token_hex(12), time.time()))
    data = personal_workspace.workspace(uid)
    assert data["practice"]["tasks"] == 1
    assert not any(a["earned_at"] for a in data["achievements"])


def test_finished_duel_private_and_idempotent():
    a, b = account(), account()
    p = server.DuelPlayer("a", "Первый", owner_user_id=a)
    q = server.DuelPlayer("b", "Чужое имя", email="private@example.test", owner_user_id=b)
    room = server.DuelRoom("TEST", "center", "rostov", p)
    room.players["b"] = q
    room.start_time = time.time()
    room.questions = [{}] * 3
    room.round_answers = {str(i): {"a": {"correct": True, "distance": 1}} for i in range(3)}
    p.score, p.finish_time = 9, room.start_time + 10
    q.finish_time = p.finish_time
    personal_workspace.record_duel(room)
    assert personal_workspace.workspace(a)["duels"]["total"] == 0
    room.status, room.winner = "finished", "a"
    for _ in range(2):
        personal_workspace.record_duel(room)
    data = login(a).get("/api/profile").json()
    assert data["duels"]["total"] == data["duels"]["wins"] == 1
    assert data["duels"]["rating"] is None
    assert "private@example.test" not in str(data) and "Чужое имя" not in str(data)
    assert {r["id"] for r in data["achievements"] if r["earned_at"]} == {"duel_master","sniper","speedrunner"}
    assert personal_workspace.workspace(b)["duels"]["losses"] == 1
    assert personal_workspace.workspace(account())["duels"]["history"] == []


def test_migration_from_v10_keeps_history(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "v10.db"))
    with monkeypatch.context() as patch:
        patch.setattr(db, "SCHEMA_MIGRATIONS", db.SCHEMA_MIGRATIONS[:10])
        db.init_db()
        uid = account()
        attempts(uid)
    db.init_db()
    first = personal_workspace.workspace(uid)
    db.init_db()
    assert first["practice"]["answers"] == 5
    assert first == personal_workspace.workspace(uid)
    with db._read_conn() as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_http_duel_history_after_room_cleanup():
    a, b = account(), account()
    host, guest = login(a), login(b)
    created = host.post("/api/duel/create", json={"mode": "center", "region": "rostov"}).json()
    code = created["room_id"]
    joined = guest.post("/api/duel/join", json={"room_id": code}).json()
    for client, player in ((host, created), (guest, joined)):
        assert client.post(f"/api/duel/action/{code}", json={
            "player_id": player["player_id"], "action": "ready"}).status_code == 200
    assert guest.post(f"/api/duel/action/{code}", json={
        "player_id": joined["player_id"], "action": "surrender"}).status_code == 200
    server.active_duel_rooms.pop(code, None)
    assert login(a).get("/api/profile").json()["duels"]["wins"] == 1
    assert login(b).get("/api/profile").json()["duels"]["losses"] == 1


def test_verified_history_uses_distinct_rules():
    verified = dict(verification_status="verified_exam", is_exam=1, region="rostov",
                    created_at=100, score=10, max_score=10, violations=1, quiz_type="river")
    _, dates = personal_workspace._progress([], [verified], None, [])
    assert dates == {"hydrologist": 100, "first_steps": 100, "don_master": 100}
    _, dates = personal_workspace._progress([], [dict(verified, violations=0, quiz_type="mixed")], 123, [])
    assert dates["steel_nerves"] == dates["geo_erudite"] == 100
    assert dates["researcher"] == 123 and "hydrologist" not in dates
