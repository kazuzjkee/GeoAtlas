"""Education API access and migration checks on an isolated SQLite database."""

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
import pytest

import db
import education_store
import server
from education_templates import TEMPLATES
from routers.education import AssignmentSpecification


@pytest.fixture
def education_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "education.db"))
    db.init_db()
    db.init_db()  # migration is repeatable
    with db._conn() as conn:
        now = time.time()
        conn.executemany("""INSERT INTO users(id,email,full_name,role,created_at,updated_at)
            VALUES (?,?,?,?,?,?)""", [
                (1, "teacher@test.invalid", "Преподаватель", "teacher", now, now),
                (2, "student@test.invalid", "Студент", "student", now, now),
                (3, "other@test.invalid", "Другой преподаватель", "teacher", now, now),
                (4, "stranger@test.invalid", "Другой студент", "student", now, now),
            ])
        conn.commit()
    yield
    server.app.dependency_overrides.clear()


def _client(user_id: int, role: str) -> TestClient:
    server.app.dependency_overrides[server.require_authenticated_user] = lambda: {"id": user_id, "role": role}
    return TestClient(server.app)


def test_education_templates_and_initial_geometry_validation():
    assert len(TEMPLATES) >= 6
    assert len({template["id"] for template in TEMPLATES}) == len(TEMPLATES)
    for template in TEMPLATES:
        spec = {key: value for key, value in template.items() if key in AssignmentSpecification.model_fields}
        spec.setdefault("max_score", 10)
        spec.setdefault("initial_settings", {})
        assert AssignmentSpecification.model_validate(spec).layers == template["layers"]
    valid = dict(title="Карта", goal="Анализ", instruction="Постройте карту", region="rostov",
                 kind="laboratory", max_score=10, rubric="Проверка")
    with pytest.raises(ValueError):
        AssignmentSpecification.model_validate({**valid, "layers": ["made_up_layer"]})
    with pytest.raises(ValueError):
        AssignmentSpecification.model_validate({**valid, "initial_settings": {"objects": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [999, 999]}}]}})


def test_education_group_invite_membership_and_isolation(education_db):
    teacher = _client(1, "teacher")
    response = teacher.post("/api/education/groups", json={"name": "Группа А", "discipline": "География", "description": "Курс"})
    assert response.status_code == 200, response.text
    group_id = response.json()["group"]["id"]
    invite = teacher.post(f"/api/education/groups/{group_id}/invites", json={"ttl_hours": 1})
    assert invite.status_code == 200
    token = invite.json()["invite"]["token"]
    with db._conn() as conn:
        assert token not in str(conn.execute("SELECT token_hash FROM edu_invites").fetchone()[0])

    student = _client(2, "student")
    assert student.post("/api/education/groups", json={"name": "X", "discipline": "Y"}).status_code == 403
    assert student.post("/api/education/join", json={"token": token}).status_code == 200
    assert student.post("/api/education/join", json={"token": token}).status_code == 200
    assert len(student.get("/api/education/groups").json()["groups"]) == 1
    assert student.get(f"/api/education/groups/{group_id}").json()["group"].get("members") is None
    assert student.patch(f"/api/education/groups/{group_id}", json={"archived": True}).status_code == 403

    other_teacher = _client(3, "teacher")
    assert other_teacher.get(f"/api/education/groups/{group_id}").status_code == 404
    assert other_teacher.post(f"/api/education/groups/{group_id}/invites", json={}).status_code == 404
    assert other_teacher.delete(f"/api/education/groups/{group_id}/members/2").status_code == 404

    teacher = _client(1, "teacher")
    assert len(teacher.get(f"/api/education/groups/{group_id}").json()["group"]["members"]) == 1
    invite_id = invite.json()["invite"]["id"]
    assert teacher.delete(f"/api/education/groups/{group_id}/invites/{invite_id}").status_code == 200
    student = _client(2, "student")
    assert student.post("/api/education/join", json={"token": token}).status_code == 404


def test_expired_invite_and_schema_preserve_existing_users(education_db):
    teacher = _client(1, "teacher")
    group_id = teacher.post("/api/education/groups", json={"name": "Б", "discipline": "ГИС"}).json()["group"]["id"]
    invite = teacher.post(f"/api/education/groups/{group_id}/invites", json={}).json()["invite"]
    with db._conn() as conn:
        conn.execute("UPDATE edu_invites SET expires_at=? WHERE id=?", (time.time() - 1, invite["id"]))
        conn.commit()
    student = _client(2, "student")
    assert student.post("/api/education/join", json={"token": invite["token"]}).status_code == 404
    db.init_db()
    with db._conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 4
        assert conn.execute("SELECT COUNT(*) FROM edu_groups").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM schema_migrations WHERE version=3").fetchone()[0] == 1


def test_assignment_snapshot_review_and_access(education_db):
    teacher = _client(1, "teacher")
    group_id = teacher.post("/api/education/groups", json={"name": "Топография", "discipline": "География"}).json()["group"]["id"]
    token = teacher.post(f"/api/education/groups/{group_id}/invites", json={}).json()["invite"]["token"]
    student = _client(2, "student")
    assert student.post("/api/education/join", json={"token": token}).status_code == 200
    project = db.create_lab_project(2, "Исследование", "Исходное", "rostov", {"layers": ["dem"], "value": 10})
    spec = {"title": "Профиль", "goal": "Исследовать рельеф", "instruction": "Постройте профиль",
            "region": "rostov", "kind": "terrain_profile", "max_score": 10, "rubric": "Профиль и вывод",
            "allow_resubmit": False}
    teacher = _client(1, "teacher")
    assignment_id = teacher.post(f"/api/education/groups/{group_id}/assignments", json=spec).json()["assignment"]["id"]
    updated = {**spec, "title": "Новая версия профиля"}
    assert teacher.put(f"/api/education/assignments/{assignment_id}", json=updated).json()["assignment"]["current_version"] == 2
    student = _client(2, "student")
    assert student.get(f"/api/education/assignments/{assignment_id}").status_code == 404
    assert student.post(f"/api/education/assignments/{assignment_id}/submissions",
                        json={"project_id": project["id"]}).status_code == 409
    assert student.post(f"/api/education/groups/{group_id}/assignments", json=spec).status_code == 403
    teacher = _client(1, "teacher")
    assert teacher.patch(f"/api/education/assignments/{assignment_id}/status",
                         params={"status": "published"}).status_code == 200
    student = _client(2, "student")
    submission = student.post(f"/api/education/assignments/{assignment_id}/submissions",
                              json={"project_id": project["id"], "description": "Вывод"})
    assert submission.status_code == 200, submission.text
    submission_id = submission.json()["submission"]["id"]
    assert submission.json()["submission"]["assignment_version"] == 2
    db.update_lab_project(2, project["id"], "Изменено", "Новый текст", "rostov", {"value": 999})
    assert student.get(f"/api/education/submissions/{submission_id}").json()["submission"]["snapshot"]["state"]["value"] == 10
    assert student.get(f"/api/education/submissions/{submission_id}").json()["submission"]["snapshot"]["assignment_specification"]["title"] == "Новая версия профиля"
    teacher = _client(1, "teacher")
    changed = {**spec, "title": "Версия после отправки", "max_score": 20}
    assert teacher.put(f"/api/education/assignments/{assignment_id}", json=changed).json()["assignment"]["current_version"] == 3
    student = _client(2, "student")
    assert student.get(f"/api/education/submissions/{submission_id}").json()["submission"]["snapshot"]["assignment_specification"]["max_score"] == 10
    assert student.post(f"/api/education/submissions/{submission_id}/review",
                        json={"action": "reviewed", "score": 5}).status_code == 403
    stranger = _client(4, "student")
    assert stranger.get(f"/api/education/submissions/{submission_id}").status_code == 404
    assert stranger.get("/api/education/notifications").json()["unread"] == 0
    other_teacher = _client(3, "teacher")
    assert other_teacher.get(f"/api/education/submissions/{submission_id}").status_code == 404
    assert other_teacher.post(f"/api/education/submissions/{submission_id}/review",
                              json={"action": "reviewed", "score": 5}).status_code == 404
    teacher = _client(1, "teacher")
    assert teacher.post(f"/api/education/submissions/{submission_id}/review",
                        json={"action": "reviewed", "score": 11}).status_code == 400
    assert teacher.post(f"/api/education/submissions/{submission_id}/review",
                        json={"action": "revision", "comment": "Уточнить профиль"}).status_code == 200
    student = _client(2, "student")
    assert student.get("/api/education/notifications").json()["unread"] >= 1
    second = student.post(f"/api/education/assignments/{assignment_id}/submissions",
                          json={"project_id": project["id"]})
    assert second.status_code == 200 and second.json()["submission"]["attempt"] == 2
    teacher = _client(1, "teacher")
    assert teacher.post(f"/api/education/submissions/{second.json()['submission']['id']}/review",
                        json={"action": "reviewed", "score": 9}).status_code == 200
    with db._conn() as conn:
        conn.execute("UPDATE users SET full_name='=1+1' WHERE id=2")
        conn.commit()
    csv_response = teacher.get(f"/api/education/groups/{group_id}/gradebook.csv")
    assert csv_response.status_code == 200
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    assert "'=1+1" in csv_response.text
    student = _client(2, "student")
    assert student.post(f"/api/education/assignments/{assignment_id}/submissions",
                        json={"project_id": project["id"]}).status_code == 409
    assert db.delete_lab_project(2, project["id"])
    assert student.get(f"/api/education/submissions/{submission_id}").json()["submission"]["snapshot"]["state"]["value"] == 10


def test_work_status_deadline_and_concurrent_submission(education_db):
    teacher = _client(1, "teacher")
    group_id = teacher.post("/api/education/groups", json={"name": "В", "discipline": "ГИС"}).json()["group"]["id"]
    token = teacher.post(f"/api/education/groups/{group_id}/invites", json={}).json()["invite"]["token"]
    student = _client(2, "student")
    assert student.post("/api/education/join", json={"token": token}).status_code == 200
    project = db.create_lab_project(2, "Работа", "", "rostov", {"objects": []})
    spec = {"title": "Задание", "goal": "Исследование", "instruction": "Сохраните проект",
            "region": "rostov", "kind": "laboratory", "max_score": 10, "rubric": "Карта"}
    teacher = _client(1, "teacher")
    assignment_id = teacher.post(f"/api/education/groups/{group_id}/assignments", json=spec).json()["assignment"]["id"]
    teacher.patch(f"/api/education/assignments/{assignment_id}/status", params={"status": "published"})
    student = _client(2, "student")
    assert student.get(f"/api/education/assignments/{assignment_id}").json()["assignment"]["student_status"] == "not_started"
    assert student.put(f"/api/education/assignments/{assignment_id}/work", json={"project_id": project["id"]}).status_code == 200
    assert student.get(f"/api/education/assignments/{assignment_id}").json()["assignment"]["student_status"] == "in_progress"
    assert student.put(f"/api/education/assignments/{assignment_id}/work", json={"project_id": 999999}).status_code == 404

    # BEGIN IMMEDIATE and the unique attempt constraint allow exactly one first submission.
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(lambda _: _submit_direct(assignment_id, project["id"]), range(2)))
    assert sorted(attempts) == ["conflict", "submitted"]
    assert student.get(f"/api/education/assignments/{assignment_id}").json()["assignment"]["student_status"] == "submitted"
    assert student.put(f"/api/education/assignments/{assignment_id}/work", json={"project_id": project["id"]}).status_code == 409

    teacher = _client(1, "teacher")
    late = {**spec, "title": "Просрочено", "due_at": time.time() - 10}
    late_id = teacher.post(f"/api/education/groups/{group_id}/assignments", json=late).json()["assignment"]["id"]
    teacher.patch(f"/api/education/assignments/{late_id}/status", params={"status": "published"})
    student = _client(2, "student")
    assert student.get(f"/api/education/assignments/{late_id}").json()["assignment"]["student_status"] == "overdue"
    assert student.post(f"/api/education/assignments/{late_id}/submissions", json={"project_id": project["id"]}).status_code == 409
    assert student.get(f"/api/education/groups/{group_id}/gradebook.csv").status_code == 403
    assert student.get(f"/api/laboratory/projects/{project['id']}").status_code == 200
    other_teacher = _client(3, "teacher")
    assert other_teacher.get(f"/api/laboratory/projects/{project['id']}").status_code == 404
    assert other_teacher.get(f"/api/education/groups/{group_id}/gradebook.csv").status_code == 404


def _submit_direct(assignment_id: str, project_id: int) -> str:
    try:
        education_store.submit_project(assignment_id, 2, project_id, "")
        return "submitted"
    except education_store.EducationError as exc:
        assert exc.status == 409
        return "conflict"


def test_upgrade_from_existing_schema_and_notification_isolation(education_db):
    # Simulate the pre-Education migration registry while preserving real account/project rows.
    project = db.create_lab_project(2, "Существующий проект", "", "rostov", {"value": 7})
    with db._conn() as conn:
        for table in ("edu_work", "edu_notifications", "edu_reviews", "edu_submissions",
                      "edu_assignment_versions", "edu_assignments", "edu_invites", "edu_members", "edu_groups"):
            conn.execute(f"DROP TABLE {table}")
        conn.execute("DELETE FROM schema_migrations WHERE version IN (3,4)")
        conn.commit()
    db.init_db()
    db.init_db()
    with db._conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 4
        assert conn.execute("SELECT state_json FROM lab_projects WHERE id=?", (project["id"],)).fetchone()[0] == '{"value": 7}'
        assert [row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")] == [v for v, _, _ in db.SCHEMA_MIGRATIONS]

    teacher = _client(1, "teacher")
    group_id = teacher.post("/api/education/groups", json={"name": "Тест", "discipline": "ГИС"}).json()["group"]["id"]
    token = teacher.post(f"/api/education/groups/{group_id}/invites", json={}).json()["invite"]["token"]
    student = _client(2, "student")
    student.post("/api/education/join", json={"token": token})
    spec = {"title": "Срок", "goal": "Исследование", "instruction": "Изучите карту",
            "region": "rostov", "kind": "laboratory", "max_score": 10,
            "rubric": "Карта", "due_at": time.time() + 1800}
    teacher = _client(1, "teacher")
    assignment_id = teacher.post(f"/api/education/groups/{group_id}/assignments", json=spec).json()["assignment"]["id"]
    teacher.patch(f"/api/education/assignments/{assignment_id}/status", params={"status": "published"})
    student = _client(2, "student")
    first = student.get("/api/education/notifications").json()
    second = student.get("/api/education/notifications").json()
    assert first["unread"] == second["unread"] == 2  # new assignment + due reminder, deduplicated
    notification_id = first["items"][0]["id"]
    stranger = _client(4, "student")
    assert stranger.get("/api/education/notifications").json()["unread"] == 0
    assert stranger.post(f"/api/education/notifications/{notification_id}/read").status_code == 404
    student = _client(2, "student")
    assert student.post(f"/api/education/notifications/{notification_id}/read").status_code == 200


def test_invite_guessing_is_limited(education_db):
    from routers import education
    education._invalid_invites.clear()
    student = _client(2, "student")
    for _ in range(5):
        assert student.post("/api/education/join", json={"token": "invalid-token-with-sufficient-length"}).status_code == 404
    assert student.post("/api/education/join", json={"token": "invalid-token-with-sufficient-length"}).status_code == 429
    education._invalid_invites.clear()
