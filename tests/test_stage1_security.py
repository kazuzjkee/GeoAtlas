import base64
import secrets

from fastapi.testclient import TestClient

import auth_service
import db
import server


def _student(group="G"):
    suffix = secrets.token_hex(6)
    email = f"stage1-{suffix}@example.test"
    account, _ = db.upsert_pending_registration_user(email, f"Student {suffix}", group, auth_service.hash_password("Test12345!"))
    db.mark_user_email_verified(email)
    token = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token, "session"), int(account["id"]))
    client = TestClient(server.app)
    client.cookies.set(server.SESSION_COOKIE_NAME, token)
    client.headers.update({"Sec-Fetch-Site": "same-origin"})
    return client, db.get_user_by_email(email)


def _teacher(role="teacher"):
    suffix = secrets.token_hex(6)
    username = f"stage1-{suffix}"
    teacher_id = f"teacher-{suffix}"
    password = "TestTeacher123!"
    db.save_teacher_db({"teacher_id": teacher_id, "username": username,
                        "password_hash": auth_service.hash_password(password), "role": role,
                        "full_name": f"Teacher {suffix}"})
    credential = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {credential}"}, teacher_id, username, password


def _result(submission_id, **overrides):
    return {"email": "spoofed@example.test", "name": "Spoofed", "group": "Spoofed",
            "quiz_type": "districts", "score": 3, "max_score": 5, "accuracy": 60,
            "time_spent": "1 мин", "submission_id": submission_id, **overrides}


def test_result_owner_replay_exam_downgrade_and_public_leaderboard():
    first, a = _student()
    second, b = _student()
    submission_id = "stage1-" + secrets.token_hex(8)
    original = _result(submission_id, is_exam=True, score=3, accuracy=60,
                       exam_token="fake-token", session_id="fake-session")
    saved = first.post("/api/results/save", json=original)
    assert saved.status_code == 200
    assert saved.json()["verification_status"] == "practice_unverified"
    replay = first.post("/api/results/save", json={**original, "score": 5, "accuracy": 100})
    assert replay.status_code == 200 and replay.json()["deduplicated"] is True
    assert replay.json()["score"] == 3
    assert second.post("/api/results/save", json=original).status_code == 409

    stored = next(row for row in db.load_results() if row["submission_id"] == submission_id)
    assert stored["user_id"] == a["id"]
    assert stored["email"] == a["email"]
    assert stored["is_exam"] is False and stored["exam_token"] == "" and stored["session_id"] == ""
    assert stored["score"] == 3

    leaderboard = second.get("/api/results/leaderboard")
    assert leaderboard.status_code == 200
    assert leaderboard.json()
    assert set(leaderboard.json()[0]) == {"rank", "name", "quiz_type", "score", "max_score", "accuracy"}
    assert a["email"] not in str(leaderboard.json())
    assert b["email"] not in str(leaderboard.json())


def test_batch_acknowledges_only_items_owned_by_current_student():
    first, a = _student()
    _, b = _student()
    accepted_id = "stage1-" + secrets.token_hex(8)
    rejected_id = "stage1-" + secrets.token_hex(8)
    response = first.post("/api/results/sync-batch", json={"items": [
        _result(accepted_id, owner_id=a["id"]), _result(rejected_id, owner_id=b["id"])
    ]})
    assert response.status_code == 200
    assert response.json()["accepted_ids"] == [accepted_id]
    assert response.json()["rejected_ids"] == [rejected_id]
    assert {r["submission_id"] for r in db.load_results()} >= {accepted_id}
    assert rejected_id not in {r["submission_id"] for r in db.load_results()}


def test_two_groups_have_independent_exam_sessions_and_teacher_access():
    teacher_a, id_a, _, _ = _teacher()
    teacher_b, id_b, _, _ = _teacher()
    student_a, user_a = _student()
    student_b, user_b = _student()
    group_a, group_b = "G-" + secrets.token_hex(4), "G-" + secrets.token_hex(4)
    db.save_group({"id": group_a, "name": group_a, "teacher_id": id_a,
                   "students": [{"email": user_a["email"], "name": "A"}]})
    db.save_group({"id": group_b, "name": group_b, "teacher_id": id_b,
                   "students": [{"email": user_b["email"], "name": "B"}]})
    admin = TestClient(server.app)
    payload = {"groupId": group_a, "groupName": "spoofed", "mapUrl": "/map/rostov",
               "regionName": "Ростовская область", "quizType": "districts",
               "quizTypeName": "Территории", "questionCount": 5, "timeLimitMinutes": 10}
    assert admin.post("/api/exam/launch", json=payload, headers=teacher_b).status_code == 403
    launch_a = admin.post("/api/exam/launch", json=payload, headers=teacher_a)
    launch_b = admin.post("/api/exam/launch", json={**payload, "groupId": group_b}, headers=teacher_b)
    assert launch_a.status_code == launch_b.status_code == 200
    exam_a, exam_b = launch_a.json()["session"], launch_b.json()["session"]
    assert exam_a["session_id"] != exam_b["session_id"]
    assert exam_a["group_name"] == group_a
    assert exam_a["assessment_enabled"] is False
    assert student_a.get("/api/exam/active-session").json()["session"]["session_id"] == exam_a["session_id"]
    assert student_b.get("/api/exam/active-session").json()["session"]["session_id"] == exam_b["session_id"]
    assert student_a.get(f"/api/exam/active-session?session_id={exam_b['session_id']}").json()["session"] is None
    assert admin.post("/api/exam/stop", json={"session_id": exam_b["session_id"]}, headers=teacher_a).status_code == 403
    assert admin.post("/api/exam/stop", json={"session_id": exam_a["session_id"]}, headers=teacher_a).status_code == 200
    assert student_a.get("/api/exam/active-session").json()["session"] is None
    assert student_b.get("/api/exam/active-session").json()["session"] is not None
    assert db.load_exam_session(session_id=exam_a["session_id"], active_only=False)["status"] == "stopped"

    assert admin.get("/api/student/dashboard", params={"email": user_b["email"]}, headers=teacher_a).status_code == 403
    assert admin.get("/api/student/heatmap", params={"email": user_b["email"]}, headers=teacher_a).status_code == 403
    assert admin.get("/api/student/dashboard", params={"email": user_a["email"]}, headers=teacher_a).status_code == 200
    assert admin.post("/api/branding", json={"portal_title": "wrong"}, headers=teacher_a).status_code == 403


def test_cookie_csrf_basic_throttle_and_public_practicum_projection():
    student, account = _student()
    raw = TestClient(server.app)
    raw.cookies.update(student.cookies)
    assert raw.post("/api/results/save", json=_result("stage1-" + secrets.token_hex(8))).status_code == 403
    assert student.post("/api/results/save", json=_result("stage1-" + secrets.token_hex(8))).status_code == 200

    _, _, username, password = _teacher()
    for _ in range(3):
        bad = base64.b64encode(f"{username}:wrong".encode()).decode()
        assert raw.get("/api/admin/groups", headers={"Authorization": f"Basic {bad}"}).status_code == 401
    good = base64.b64encode(f"{username}:{password}".encode()).decode()
    assert raw.get("/api/admin/groups", headers={"Authorization": f"Basic {good}"}).status_code == 401

    for region in ("rostov", "krasnodar"):
        response = raw.get("/api/practicum/tasks", params={"region": region})
        assert response.status_code == 200 and response.json()["tasks"]
        for task in response.json()["tasks"]:
            assert not any(key.startswith("correct_") for key in task)
            assert "geo_context" not in task
        choice = next(task for task in response.json()["tasks"] if task["interaction"] == "choice")
        submitted = student.post("/api/practicum/submit", json={
            "task_id": choice["task_id"], "user_answer": choice["options"][0]["id"]
        })
        assert submitted.status_code == 200
        assert submitted.json()["explanation"]["correct_answer"]


def test_flashcard_event_replay_two_devices_and_owner_boundary():
    first, account = _student()
    second = TestClient(server.app)
    second.cookies.update(first.cookies)
    second.headers.update({"Sec-Fetch-Site": "same-origin"})
    stranger, other = _student()
    slug = "oktmo"
    event_id = "card-" + secrets.token_hex(8)
    payload = {"term_slug": slug, "viewed": True, "card_status": "known", "event_id": event_id}
    initial = first.post("/api/student/terms/progress", json=payload)
    replay = second.post("/api/student/terms/progress", json=payload)
    assert initial.status_code == replay.status_code == 200
    assert initial.json()["item"]["repetitions"] == replay.json()["item"]["repetitions"] == 1
    assert initial.json()["item"]["next_review_at"] == replay.json()["item"]["next_review_at"]
    assert second.get("/api/student/terms/progress").json()["items"][slug]["repetitions"] == 1

    import time
    foreign_snapshot = stranger.post("/api/student/terms/sync", json={"items": [{
        "term_slug": slug, "owner_id": account["id"], "card_status": "known",
        "repetitions": 50, "last_reviewed_at": time.time() - 1,
    }]})
    assert foreign_snapshot.status_code == 200
    assert slug not in foreign_snapshot.json()["items"]
    assert db.get_student_terms_progress(other["id"])["items"].get(slug) is None


def test_duel_requires_owner_and_server_checked_actions_survive_reload():
    host, _ = _student()
    join, _ = _student()
    outsider, _ = _student()
    created = host.post("/api/duel/create", json={"mode": "center", "region": "rostov", "host_email": "spoofed@example.test"})
    assert created.status_code == 200
    room_id, host_id = created.json()["room_id"], created.json()["player_id"]
    assert "email" not in str(created.json()["room"])
    assert all("lat" not in q and "lon" not in q for q in created.json()["room"]["questions"])
    assert outsider.get(f"/api/duel/state/{room_id}").status_code == 403
    assert outsider.post("/api/duel/join", json={"room_id": room_id, "player_id": host_id}).status_code == 403
    joined = join.post("/api/duel/join", json={"room_id": room_id})
    assert joined.status_code == 200
    join_id = joined.json()["player_id"]
    assert outsider.post(f"/api/duel/action/{room_id}", json={"player_id": host_id, "action": "ready"}).status_code == 403
    host.post(f"/api/duel/action/{room_id}", json={"player_id": host_id, "action": "ready"})
    join.post(f"/api/duel/action/{room_id}", json={"player_id": join_id, "action": "ready"})
    bad_score = host.post(f"/api/duel/action/{room_id}", json={"player_id": host_id,
        "action": "answer_center", "payload": {"question_index": 0, "points": 3, "distance": 0}})
    assert bad_score.json()["room"]["players"][0]["score"] == 0
    question = server.active_duel_rooms[room_id].questions[0]
    good = host.post(f"/api/duel/action/{room_id}", json={"player_id": host_id,
        "action": "answer_center", "payload": {"question_index": 0, "lat": question["lat"], "lon": question["lon"]}})
    assert good.json()["room"]["players"][0]["score"] == 3
    replay = host.post(f"/api/duel/action/{room_id}", json={"player_id": host_id,
        "action": "answer_center", "payload": {"question_index": 0, "lat": question["lat"], "lon": question["lon"]}})
    assert replay.json()["room"]["players"][0]["score"] == 3
    server.active_duel_rooms.clear()
    server.load_duel_rooms_from_disk()
    assert host.get(f"/api/duel/state/{room_id}").json()["room"]["players"][0]["score"] == 3


def test_puzzle_rejects_unknown_duplicate_and_replayed_actions():
    host, _ = _student()
    join, _ = _student()
    created = host.post("/api/duel/create", json={"mode": "puzzle", "region": "rostov"}).json()
    room_id, host_id = created["room_id"], created["player_id"]
    join_id = join.post("/api/duel/join", json={"room_id": room_id}).json()["player_id"]
    host.post(f"/api/duel/action/{room_id}", json={"player_id": host_id, "action": "ready"})
    join.post(f"/api/duel/action/{room_id}", json={"player_id": join_id, "action": "ready"})
    path = f"/api/duel/action/{room_id}"
    unknown = host.post(path, json={"player_id": host_id, "action": "place_piece",
                                    "payload": {"district_id": "unknown", "placed_count": 999}})
    assert unknown.json()["room"]["players"][0]["progress"] == 0
    piece = created["room"]["puzzle_piece_ids"][0]
    placed = host.post(path, json={"player_id": host_id, "action": "place_piece",
                                   "payload": {"district_id": piece, "placed_count": 999}})
    assert placed.json()["room"]["players"][0]["progress"] == 1
    duplicate = host.post(path, json={"player_id": host_id, "action": "place_piece",
                                      "payload": {"district_id": piece, "placed_count": 999}})
    assert duplicate.json()["room"]["players"][0]["progress"] == 1
    mistake = {"player_id": host_id, "action": "puzzle_mistake", "payload": {"action_id": "mistake-once"}}
    once = host.post(path, json=mistake)
    twice = host.post(path, json=mistake)
    assert once.json()["room"]["players"][0]["mistakes"] == twice.json()["room"]["players"][0]["mistakes"] == 1
