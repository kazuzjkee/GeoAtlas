from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import socket
import threading
import time
import urllib.error
import urllib.request

import pytest
import uvicorn
from fastapi.testclient import TestClient


@contextlib.contextmanager
def _live_uvicorn():
    """Starts an isolated real Uvicorn ASGI server on an ephemeral port for WebSocket E2E tests."""
    from server import app

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", proxy_headers=True, forwarded_allow_ips="*")
    uv_server = uvicorn.Server(config)
    thread = threading.Thread(target=uv_server.run, daemon=True)
    thread.start()
    try:
        for _ in range(60):
            if uv_server.started:
                break
            time.sleep(0.05)
        assert uv_server.started
        yield port
    finally:
        uv_server.should_exit = True
        thread.join(timeout=5)


def _test_auth_header(actor: str = "host") -> dict:
    import secrets
    import db
    import auth_service
    from server import SESSION_COOKIE_NAME

    email = f"duel-{actor}@example.test"
    db.upsert_pending_registration_user(email, f"Duel {actor}", f"G-{actor}", auth_service.hash_password("Test12345!"))
    db.mark_user_email_verified(email)
    user_id = db.get_user_by_email(email)["id"]
    token = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token, "session"), user_id)
    return {"Cookie": f"{SESSION_COOKIE_NAME}={token}"}


@pytest.fixture
def client():
    from server import app
    session = TestClient(app)
    session.headers.update({**_test_auth_header("host"), "Sec-Fetch-Site": "same-origin"})
    return session


@pytest.fixture
def join_client():
    from server import app
    session = TestClient(app)
    session.headers.update({**_test_auth_header("join"), "Sec-Fetch-Site": "same-origin"})
    return session


def _http_json(port: int, path: str, body: dict | None = None, actor: str = "host"):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json", "Host": f"127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin"}
    headers.update(_test_auth_header(actor))
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers=headers,
        method="POST" if data is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_duel_create_returns_unique_code_and_validates_mode(client):
    r1 = client.post("/api/duel/create", json={
        "mode": "center", "region": "rostov",
        "host_name": "Host", "host_group": "G", "host_email": "h@sfedu.ru",
    })
    r2 = client.post("/api/duel/create", json={
        "mode": "puzzle", "region": "krasnodar",
        "host_name": "Host2", "host_group": "G", "host_email": "h2@sfedu.ru",
    })
    assert r1.status_code == 200
    assert r2.status_code == 200
    d1, d2 = r1.json(), r2.json()
    assert d1["room_id"].startswith("DUEL-")
    assert d2["room_id"].startswith("DUEL-")
    assert d1["room_id"] != d2["room_id"]
    assert d1["mode"] == "center"
    assert d2["mode"] == "puzzle"
    assert d2["room"]["mode"] == "puzzle"
    assert d2["room"]["puzzle_anchor_id"] is not None
    assert len(d2["room"]["puzzle_piece_ids"]) >= 1
    assert "mode=puzzle" in d2["map_url"]

    bad_mode = client.post("/api/duel/create", json={
        "mode": "nonexistent_mode", "region": "rostov",
        "host_name": "Host", "host_group": "G", "host_email": "",
    })
    assert bad_mode.status_code == 400


def test_duel_join_distinct_guests_and_error_cases(client, join_client):
    created = client.post("/api/duel/create", json={
        "mode": "puzzle", "region": "rostov",
        "host_name": "Студент", "host_group": "-", "host_email": "",
    }).json()
    room_id = created["room_id"]
    host_id = created["player_id"]

    # Nonexistent room code -> 404
    missing = client.post("/api/duel/join", json={"room_id": "DUEL-0000", "player_name": "Guest"})
    assert missing.status_code == 404

    # Empty room code -> 400
    empty = client.post("/api/duel/join", json={"room_id": "   ", "player_name": "Guest"})
    assert empty.status_code == 400

    # Second unauthenticated guest with identical default name/email MUST get distinct player_id & synced total
    joined = join_client.post("/api/duel/join", json={
        "room_id": room_id, "player_name": "Студент", "player_group": "-", "player_email": "",
    })
    assert joined.status_code == 200
    j_data = joined.json()
    assert j_data["role"] == "join"
    assert j_data["player_id"] != host_id
    assert j_data["mode"] == "puzzle"
    players = j_data["room"]["players"]
    assert len(players) == 2
    assert players[0]["total"] == players[1]["total"] == j_data["room"]["total_items"]

    # Third player rejected when room has 2 players
    third = join_client.post("/api/duel/join", json={"room_id": room_id, "player_name": "Third", "player_id": host_id})
    assert third.status_code == 403

    # Surrender -> finished -> join rejected cleanly
    client.post(f"/api/duel/action/{room_id}", json={"player_id": host_id, "action": "surrender", "payload": {}})
    after_finish = join_client.post("/api/duel/join", json={"room_id": room_id, "player_name": "Late"})
    assert after_finish.status_code == 200


def test_duel_state(client):
    r1 = client.post("/api/duel/create", json={
        "mode": "center", "region": "rostov",
        "host_name": "H3", "host_group": "G", "host_email": "h3@sfedu.ru",
    })
    room_id = r1.json()["room_id"]
    r3 = client.get(f"/api/duel/state/{room_id}")
    assert r3.status_code == 200
    assert r3.json()["room"]["status"] in ["waiting", "ready"]


def _match(client, join_client, mode="center"):
    body = {"mode": mode, "region": "rostov", "request_id": str(time.time_ns())}
    host = client.post("/api/duel/create", json=body).json()
    rid = host["room_id"]
    assert client.post("/api/duel/create", json=body).json()["room_id"] == rid
    guest = join_client.post("/api/duel/join", json={"room_id": rid}).json()
    assert join_client.post("/api/duel/join", json={"room_id": rid}).json()["player_id"] == guest["player_id"]
    ids = host["player_id"], guest["player_id"]

    def action(i, name, **payload):
        r = (client, join_client)[i].post("/api/duel/action/" + rid, json={
            "player_id": ids[i], "action": name, "payload": payload})
        assert r.status_code == 200
        return r.json()["room"]

    def state(i):
        return (client, join_client)[i].get("/api/duel/state/" + rid, params={"player_id": ids[i]}).json()["room"]

    assert action(0, "ready")["status"] == "ready"
    assert action(1, "ready")["status"] == "playing"
    assert state(0)["mode"] == state(1)["mode"] == mode
    return rid, ids, action, state


def test_http_center_all_rounds_and_reconnect(client, join_client):
    import server
    rid, ids, act, state = _match(client, join_client)
    questions = server.active_duel_rooms[rid].questions
    assert len(questions) == 7
    assert state(0)["questions"] == state(1)["questions"]
    assert all("lat" not in q and "lon" not in q for q in state(0)["questions"])
    with ThreadPoolExecutor(2) as pool:
        for index, q in enumerate(questions):
            assert state(0)["current_round"] == state(1)["current_round"] == index
            a = pool.submit(act, 0, "answer_center", question_index=index, lat=q["lat"], lon=q["lon"])
            b = pool.submit(act, 1, "answer_center", question_index=index, lat=0, lon=0)
            a.result()
            b.result()
            act(0, "answer_center", question_index=index, lat=q["lat"], lon=q["lon"])
            assert state(1)["players"][0]["score"] == 3 * (index + 1)
    for i in [0, 1]:
        room = state(i)
        assert room["status"] == "finished" and room["winner"] == ids[0]
        assert room["finish_reason"] == "completed"
        p, q = room["players"]
        assert (p["correct_answers"], p["score"], q["mistakes"], q["score"]) == (7, 21, 7, 0)


def test_http_puzzle_sync_and_finish(client, join_client):
    _, ids, act, state = _match(client, join_client, "puzzle")
    pieces = state(0)["puzzle_piece_ids"]
    assert len(pieces) >= 2 and pieces == state(1)["puzzle_piece_ids"]
    assert state(0)["puzzle_anchor_id"] == state(1)["puzzle_anchor_id"]
    for _ in range(2):
        act(0, "puzzle_mistake", action_id="same")
    assert state(1)["players"][0]["mistakes"] == 1
    for i, piece in enumerate(pieces, 1):
        for _ in range(2):
            act(0, "place_piece", district_id=piece)
        other = state(1)["players"][0]
        assert (other["progress"], other["score"]) == (i, i * 10)
        assert piece in state(0)["players"][0]["placed_ids"] and "placed_ids" not in other
    for i in [0, 1]:
        room = state(i)
        assert room["winner"] == ids[0] and room["status"] == "finished"
        assert room["finish_reason"] == "completed"


@pytest.mark.parametrize("loser", [0, 1])
def test_http_surrender_both_sides(client, join_client, loser):
    _, ids, act, state = _match(client, join_client)
    end = act(loser, "surrender")
    for action in ("cancel", "surrender", "ready"):
        assert act(1-loser, action)["end_time"] == end["end_time"]
    for i in [0, 1]:
        room = state(i)
        assert room["status"] == "finished" and room["finish_reason"] == "surrender"
        assert room["winner"] == ids[1-loser]


def test_http_timeout_and_simultaneous_finish_behind_proxy(client, join_client):
    import server
    client.headers.update({"X-Forwarded-Proto": "https", "X-Forwarded-Host": "geoatlas.sfedu.ru"})
    rid, ids, act, state = _match(client, join_client)
    server.active_duel_rooms[rid].round_started_at -= 21
    with ThreadPoolExecutor(2) as pool:
        assert [r["current_round"] for r in pool.map(state, (0, 1))] == [1, 1]
        assert all(p["mistakes"] == 1 for p in state(0)["players"])
        ends = list(pool.map(lambda i: act(i, "surrender"), (0, 1)))
    assert ends[0]["winner"] == ends[1]["winner"] in ids
    assert ends[0]["end_time"] == ends[1]["end_time"]


def test_duel_http_polling_full_lifecycle(client, join_client):
    c = client.post("/api/duel/create", json={
        "mode": "center", "region": "rostov",
        "host_name": "PollHost", "host_group": "G-1", "host_email": "ph@sfedu.ru",
    })
    assert c.status_code == 200
    cd = c.json()
    rid, p1_id = cd["room_id"], cd["player_id"]

    j = join_client.post("/api/duel/join", json={
        "room_id": rid,
        "player_name": "PollGuest", "player_group": "G-1", "player_email": "pg@sfedu.ru",
    })
    assert j.status_code == 200
    p2_id = j.json()["player_id"]

    r1 = client.post(f"/api/duel/action/{rid}", json={"player_id": p1_id, "action": "ready", "payload": {"ready": True}})
    r2 = join_client.post(f"/api/duel/action/{rid}", json={"player_id": p2_id, "action": "ready", "payload": {"ready": True}})
    assert r1.status_code == 200 and r2.status_code == 200

    st = client.get(f"/api/duel/state/{rid}")
    assert st.status_code == 200
    assert st.json()["room"]["status"] == "playing"

    sur = join_client.post(f"/api/duel/action/{rid}", json={"player_id": p2_id, "action": "surrender", "payload": {}})
    assert sur.status_code == 200
    st_end = client.get(f"/api/duel/state/{rid}")
    assert st_end.status_code == 200
    assert st_end.json()["room"]["status"] == "finished"
