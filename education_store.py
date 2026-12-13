"""Transactional storage for the Education 2.3.2 module.

Only account IDs from the existing users table are accepted. Legacy LMS groups
are kept separate because their membership is a JSON string without user IDs.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import secrets
import time
import uuid
from typing import Any, Iterator

import db


class EducationError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@contextmanager
def _read_conn() -> Iterator[Any]:
    """Open an isolated read connection for concurrent WAL reads without write-lock contention."""
    conn = db._conn()
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
    finally:
        conn.close()


@contextmanager
def _transaction() -> Iterator[Any]:
    conn = db._conn()
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _one(conn: Any, sql: str, *args: Any) -> dict[str, Any] | None:
    row = conn.execute(sql, args).fetchone()
    return dict(row) if row else None


def _id() -> str:
    return uuid.uuid4().hex


def _require_owner(conn: Any, group_id: str, user_id: int) -> dict[str, Any]:
    group = _one(conn, "SELECT * FROM edu_groups WHERE id=? AND owner_id=?", group_id, user_id)
    if not group:
        raise EducationError(404, "Учебная группа не найдена")
    return group


def _require_member(conn: Any, group_id: str, user_id: int) -> None:
    if not _one(conn, "SELECT 1 FROM edu_members WHERE group_id=? AND user_id=?", group_id, user_id):
        raise EducationError(404, "Учебная группа не найдена")


def create_group(owner_id: int, name: str, discipline: str, description: str) -> dict[str, Any]:
    now = time.time()
    group_id = _id()
    with _transaction() as conn:
        conn.execute("INSERT INTO edu_groups VALUES (?,?,?,?,?,0,?,?)",
                     (group_id, owner_id, name, discipline, description, now, now))
        return _require_owner(conn, group_id, owner_id)


def list_groups(user_id: int, teacher: bool) -> list[dict[str, Any]]:
    with _read_conn() as conn:
        if teacher:
            rows = conn.execute("""SELECT g.*, COUNT(m.user_id) AS member_count
                FROM edu_groups g LEFT JOIN edu_members m ON m.group_id=g.id
                WHERE g.owner_id=? GROUP BY g.id ORDER BY g.archived,g.created_at DESC""", (user_id,))
        else:
            rows = conn.execute("""SELECT g.id,g.name,g.discipline,g.description,g.archived,g.created_at,g.updated_at
                FROM edu_groups g JOIN edu_members m ON m.group_id=g.id
                WHERE m.user_id=? ORDER BY g.archived,g.created_at DESC""", (user_id,))
        return [dict(row) for row in rows]


def group_detail(group_id: str, user_id: int, teacher: bool) -> dict[str, Any]:
    with _read_conn() as conn:
        if teacher:
            group = _require_owner(conn, group_id, user_id)
            members = conn.execute("""SELECT u.id,u.full_name,u.email,m.joined_at FROM edu_members m
                JOIN users u ON u.id=m.user_id WHERE m.group_id=? ORDER BY u.full_name""", (group_id,))
            group["members"] = [dict(row) for row in members]
        else:
            _require_member(conn, group_id, user_id)
            group = _one(conn, "SELECT id,name,discipline,description,archived,created_at,updated_at FROM edu_groups WHERE id=?", group_id)
        return group


def update_group(group_id: str, owner_id: int, *, name: str | None = None,
                 discipline: str | None = None, description: str | None = None,
                 archived: bool | None = None) -> dict[str, Any]:
    with _transaction() as conn:
        group = _require_owner(conn, group_id, owner_id)
        values = {"name": group["name"] if name is None else name,
                  "discipline": group["discipline"] if discipline is None else discipline,
                  "description": group["description"] if description is None else description,
                  "archived": group["archived"] if archived is None else int(archived)}
        conn.execute("""UPDATE edu_groups SET name=?,discipline=?,description=?,archived=?,updated_at=?
            WHERE id=?""", (values["name"], values["discipline"], values["description"],
                             values["archived"], time.time(), group_id))
        return _require_owner(conn, group_id, owner_id)


def create_invite(group_id: str, owner_id: int, ttl_hours: int) -> dict[str, Any]:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _transaction() as conn:
        group = _require_owner(conn, group_id, owner_id)
        if group["archived"]:
            raise EducationError(409, "Группа архивирована")
        invite_id = _id()
        expires = now + ttl_hours * 3600
        conn.execute("INSERT INTO edu_invites VALUES (?,?,?,?,0,?)",
                     (invite_id, group_id, hashlib.sha256(token.encode()).hexdigest(), expires, now))
        return {"id": invite_id, "token": token, "expires_at": expires}


def list_invites(group_id: str, owner_id: int) -> list[dict[str, Any]]:
    with _read_conn() as conn:
        _require_owner(conn, group_id, owner_id)
        return [dict(row) for row in conn.execute(
            "SELECT id,expires_at,revoked,created_at FROM edu_invites WHERE group_id=? ORDER BY created_at DESC",
            (group_id,))]


def revoke_invite(group_id: str, invite_id: str, owner_id: int) -> None:
    with _transaction() as conn:
        _require_owner(conn, group_id, owner_id)
        cur = conn.execute("UPDATE edu_invites SET revoked=1 WHERE id=? AND group_id=?", (invite_id, group_id))
        if not cur.rowcount:
            raise EducationError(404, "Приглашение не найдено")


def join_by_invite(user_id: int, token: str) -> dict[str, Any]:
    digest = hashlib.sha256(token.encode()).hexdigest()
    with _transaction() as conn:
        invite = _one(conn, """SELECT i.*,g.archived FROM edu_invites i JOIN edu_groups g ON g.id=i.group_id
            WHERE i.token_hash=?""", digest)
        if not invite or invite["revoked"] or invite["expires_at"] <= time.time() or invite["archived"]:
            raise EducationError(404, "Приглашение недоступно")
        conn.execute("INSERT OR IGNORE INTO edu_members(group_id,user_id,joined_at) VALUES (?,?,?)",
                     (invite["group_id"], user_id, time.time()))
        for row in conn.execute("SELECT id FROM edu_assignments WHERE group_id=? AND status='published'", (invite["group_id"],)):
            notify(conn, user_id, "assignment_new", row["id"], "Доступно учебное задание")
        return _one(conn, "SELECT id,name,discipline,description,archived FROM edu_groups WHERE id=?", invite["group_id"])


def remove_member(group_id: str, student_id: int, actor_id: int, teacher: bool) -> None:
    with _transaction() as conn:
        if teacher:
            _require_owner(conn, group_id, actor_id)
        elif actor_id != student_id:
            raise EducationError(403, "Недостаточно прав")
        else:
            _require_member(conn, group_id, actor_id)
        cur = conn.execute("DELETE FROM edu_members WHERE group_id=? AND user_id=?", (group_id, student_id))
        if not cur.rowcount:
            raise EducationError(404, "Участник не найден")


def notify(conn: Any, user_id: int, kind: str, ref_id: str, message: str) -> None:
    conn.execute("""INSERT OR IGNORE INTO edu_notifications(user_id,kind,ref_id,message,created_at)
        VALUES (?,?,?,?,?)""", (user_id, kind, ref_id, message, time.time()))


def notifications(user_id: int) -> dict[str, Any]:
    with _transaction() as conn:
        now = time.time()
        for row in conn.execute("""SELECT a.id,v.specification_json FROM edu_assignments a
            JOIN edu_members m ON m.group_id=a.group_id
            JOIN edu_assignment_versions v ON v.assignment_id=a.id AND v.version=a.current_version
            WHERE m.user_id=? AND a.status='published'""", (user_id,)):
            due = json.loads(row["specification_json"]).get("due_at")
            if due is not None and 0 < due - now <= 86400 and not _one(conn,
                    "SELECT 1 FROM edu_submissions WHERE assignment_id=? AND student_id=? AND status IN ('submitted','reviewed')",
                    row["id"], user_id):
                notify(conn, user_id, "assignment_due", row["id"], "Срок выполнения задания скоро истекает")
        rows = [dict(row) for row in conn.execute("""SELECT id,kind,ref_id,message,created_at,read_at
            FROM edu_notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 50""", (user_id,))]
        return {"items": rows, "unread": sum(row["read_at"] is None for row in rows)}


def mark_notification_read(user_id: int, notification_id: int) -> None:
    with _transaction() as conn:
        cur = conn.execute("""UPDATE edu_notifications SET read_at=COALESCE(read_at,?)
            WHERE id=? AND user_id=?""", (time.time(), notification_id, user_id))
        if not cur.rowcount:
            raise EducationError(404, "Уведомление не найдено")


def _assignment(conn: Any, assignment_id: str) -> dict[str, Any]:
    row = _one(conn, """SELECT a.*,g.owner_id,g.archived AS group_archived
        FROM edu_assignments a JOIN edu_groups g ON g.id=a.group_id WHERE a.id=?""", assignment_id)
    if not row:
        raise EducationError(404, "Задание не найдено")
    specification = _one(conn, """SELECT specification_json FROM edu_assignment_versions
        WHERE assignment_id=? AND version=?""", assignment_id, row["current_version"])
    row["specification"] = json.loads(specification["specification_json"])
    return row


def create_assignment(group_id: str, owner_id: int, specification: dict[str, Any]) -> dict[str, Any]:
    with _transaction() as conn:
        group = _require_owner(conn, group_id, owner_id)
        if group["archived"]:
            raise EducationError(409, "Группа архивирована")
        assignment_id, now = _id(), time.time()
        conn.execute("INSERT INTO edu_assignments VALUES (?,?,1,'draft',?,?)", (assignment_id, group_id, now, now))
        conn.execute("INSERT INTO edu_assignment_versions VALUES (?,?,?,?)",
                     (assignment_id, 1, json.dumps(specification, ensure_ascii=False), now))
        return _assignment(conn, assignment_id)


def update_assignment(assignment_id: str, owner_id: int, specification: dict[str, Any]) -> dict[str, Any]:
    with _transaction() as conn:
        assignment = _assignment(conn, assignment_id)
        if assignment["owner_id"] != owner_id or assignment["status"] == "archived":
            raise EducationError(404, "Задание не найдено")
        version, now = assignment["current_version"] + 1, time.time()
        conn.execute("UPDATE edu_assignments SET current_version=?,updated_at=? WHERE id=?",
                     (version, now, assignment_id))
        conn.execute("INSERT INTO edu_assignment_versions VALUES (?,?,?,?)",
                     (assignment_id, version, json.dumps(specification, ensure_ascii=False), now))
        if assignment["status"] == "published":
            for row in conn.execute("SELECT user_id FROM edu_members WHERE group_id=?", (assignment["group_id"],)):
                notify(conn, row["user_id"], "assignment_updated", f"{assignment_id}:{version}",
                       "Условия учебного задания обновлены")
        return _assignment(conn, assignment_id)


def set_assignment_status(assignment_id: str, owner_id: int, status: str) -> dict[str, Any]:
    if status not in ("published", "archived"):
        raise EducationError(400, "Недопустимый статус задания")
    with _transaction() as conn:
        assignment = _assignment(conn, assignment_id)
        if assignment["owner_id"] != owner_id:
            raise EducationError(404, "Задание не найдено")
        if assignment["status"] == "archived" and status != "archived":
            raise EducationError(409, "Архивное задание нельзя опубликовать")
        if status == "published" and assignment["group_archived"]:
            raise EducationError(409, "Группа архивирована")
        conn.execute("UPDATE edu_assignments SET status=?,updated_at=? WHERE id=?", (status, time.time(), assignment_id))
        if status == "published" and assignment["status"] != "published":
            for row in conn.execute("SELECT user_id FROM edu_members WHERE group_id=?", (assignment["group_id"],)):
                notify(conn, row["user_id"], "assignment_new", assignment_id, "Опубликовано новое учебное задание")
        return _assignment(conn, assignment_id)


def list_assignments(user_id: int, teacher: bool, group_id: str | None = None) -> list[dict[str, Any]]:
    with _read_conn() as conn:
        if teacher:
            rows = conn.execute("""SELECT a.id FROM edu_assignments a JOIN edu_groups g ON g.id=a.group_id
                WHERE g.owner_id=? AND (? IS NULL OR a.group_id=?) ORDER BY a.updated_at DESC""",
                (user_id, group_id, group_id))
        else:
            rows = conn.execute("""SELECT a.id FROM edu_assignments a JOIN edu_members m ON m.group_id=a.group_id
                WHERE m.user_id=? AND a.status='published' AND (? IS NULL OR a.group_id=?)
                ORDER BY a.updated_at DESC""", (user_id, group_id, group_id))
        ids = [row["id"] for row in rows]
        assignments = [_assignment(conn, assignment_id) for assignment_id in ids]
        if not teacher:
            for assignment in assignments:
                assignment.update(_student_assignment_state(conn, assignment, user_id))
        return assignments


def _student_assignment_state(conn: Any, assignment: dict[str, Any], student_id: int) -> dict[str, Any]:
    latest = _one(conn, """SELECT status FROM edu_submissions WHERE assignment_id=? AND student_id=?
        ORDER BY attempt DESC LIMIT 1""", assignment["id"], student_id)
    work = _one(conn, "SELECT project_id FROM edu_work WHERE assignment_id=? AND student_id=?",
                assignment["id"], student_id)
    due = assignment["specification"].get("due_at")
    status = latest["status"] if latest else ("overdue" if due is not None and time.time() > due else
                                             "in_progress" if work else "not_started")
    return {"student_status": status, "work_project_id": work["project_id"] if work else None}


def assignment_detail(assignment_id: str, user_id: int, teacher: bool) -> dict[str, Any]:
    with _read_conn() as conn:
        assignment = _assignment(conn, assignment_id)
        if teacher:
            if assignment["owner_id"] != user_id:
                raise EducationError(404, "Задание не найдено")
        else:
            _require_member(conn, assignment["group_id"], user_id)
            if assignment["status"] != "published":
                raise EducationError(404, "Задание не найдено")
            assignment.update(_student_assignment_state(conn, assignment, user_id))
        return assignment


def save_work(assignment_id: str, student_id: int, project_id: int) -> dict[str, Any]:
    with _transaction() as conn:
        assignment = _assignment(conn, assignment_id)
        _require_member(conn, assignment["group_id"], student_id)
        if assignment["status"] != "published" or assignment["group_archived"]:
            raise EducationError(409, "Задание недоступно")
        now = time.time()
        spec = assignment["specification"]
        if (spec.get("opens_at") is not None and now < spec["opens_at"]) or (
                spec.get("due_at") is not None and now > spec["due_at"]):
            raise EducationError(409, "Срок выполнения задания не позволяет работу")
        previous = _one(conn, """SELECT status FROM edu_submissions WHERE assignment_id=? AND student_id=?
            ORDER BY attempt DESC LIMIT 1""", assignment_id, student_id)
        if previous and not spec.get("allow_resubmit") and previous["status"] != "revision":
            raise EducationError(409, "Повторная работа не разрешена")
        project = _one(conn, "SELECT region FROM lab_projects WHERE id=? AND user_id=?", project_id, student_id)
        if not project:
            raise EducationError(404, "Исследование не найдено")
        if project["region"] != assignment["specification"]["region"]:
            raise EducationError(400, "Регион исследования не соответствует заданию")
        conn.execute("""INSERT INTO edu_work(assignment_id,student_id,project_id,updated_at) VALUES (?,?,?,?)
            ON CONFLICT(assignment_id,student_id) DO UPDATE SET project_id=excluded.project_id,
            updated_at=excluded.updated_at""", (assignment_id, student_id, project_id, time.time()))
        return _student_assignment_state(conn, assignment, student_id)


def submit_project(assignment_id: str, student_id: int, project_id: int,
                   description: str) -> dict[str, Any]:
    with _transaction() as conn:
        assignment = _assignment(conn, assignment_id)
        if assignment["status"] != "published" or assignment["group_archived"]:
            raise EducationError(409, "Задание недоступно")
        _require_member(conn, assignment["group_id"], student_id)
        now = time.time()
        spec = assignment["specification"]
        if (spec.get("opens_at") is not None and now < spec["opens_at"]) or (
                spec.get("due_at") is not None and now > spec["due_at"]):
            raise EducationError(409, "Срок выполнения задания не позволяет отправку")
        project = _one(conn, "SELECT * FROM lab_projects WHERE id=? AND user_id=?", project_id, student_id)
        if not project:
            raise EducationError(404, "Исследование не найдено")
        if project["region"] != spec["region"]:
            raise EducationError(400, "Регион исследования не соответствует заданию")
        previous = _one(conn, """SELECT attempt,status FROM edu_submissions
            WHERE assignment_id=? AND student_id=? ORDER BY attempt DESC LIMIT 1""", assignment_id, student_id)
        if previous and not spec.get("allow_resubmit") and previous["status"] != "revision":
            raise EducationError(409, "Повторная отправка не разрешена")
        attempt = previous["attempt"] + 1 if previous else 1
        snapshot = {"project_title": project["title"], "project_description": project["description"],
                    "region": project["region"], "state": json.loads(project["state_json"]),
                    "description": description, "assignment_specification": spec,
                    "assignment_version": assignment["current_version"]}
        submission_id = _id()
        conn.execute("""INSERT INTO edu_submissions
            (id,assignment_id,student_id,attempt,assignment_version,project_id,snapshot_json,status,submitted_at)
            VALUES (?,?,?,?,?,?,?,'submitted',?)""",
            (submission_id, assignment_id, student_id, attempt, assignment["current_version"],
             project_id, json.dumps(snapshot, ensure_ascii=False), now))
        conn.execute("DELETE FROM edu_work WHERE assignment_id=? AND student_id=?", (assignment_id, student_id))
        notify(conn, assignment["owner_id"], "submission", submission_id, "Получена учебная работа")
        return {"id": submission_id, "attempt": attempt, "status": "submitted", "submitted_at": now,
                "assignment_version": assignment["current_version"]}


def _submission(conn: Any, submission_id: str, user_id: int, teacher: bool) -> dict[str, Any]:
    row = _one(conn, """SELECT s.*,a.group_id,g.owner_id,u.full_name AS student_name
        FROM edu_submissions s JOIN edu_assignments a ON a.id=s.assignment_id
        JOIN edu_groups g ON g.id=a.group_id JOIN users u ON u.id=s.student_id
        WHERE s.id=?""", submission_id)
    if not row or (row["owner_id"] != user_id if teacher else row["student_id"] != user_id):
        raise EducationError(404, "Работа не найдена")
    row["snapshot"] = json.loads(row.pop("snapshot_json"))
    row["reviews"] = [dict(review) for review in conn.execute("""SELECT action,score,comment,created_at
        FROM edu_reviews WHERE submission_id=? ORDER BY id""", (submission_id,))]
    return row


def submission_detail(submission_id: str, user_id: int, teacher: bool) -> dict[str, Any]:
    with _read_conn() as conn:
        return _submission(conn, submission_id, user_id, teacher)


def list_submissions(user_id: int, teacher: bool, assignment_id: str | None = None) -> list[dict[str, Any]]:
    with _read_conn() as conn:
        if teacher:
            rows = conn.execute("""SELECT s.id FROM edu_submissions s JOIN edu_assignments a ON a.id=s.assignment_id
                JOIN edu_groups g ON g.id=a.group_id WHERE g.owner_id=? AND (? IS NULL OR a.id=?)
                ORDER BY s.submitted_at DESC""", (user_id, assignment_id, assignment_id))
        else:
            rows = conn.execute("""SELECT id FROM edu_submissions WHERE student_id=?
                AND (? IS NULL OR assignment_id=?) ORDER BY submitted_at DESC""",
                (user_id, assignment_id, assignment_id))
        ids = [row["id"] for row in rows]
        return [_submission(conn, submission_id, user_id, teacher) for submission_id in ids]


def review_submission(submission_id: str, teacher_id: int, action: str,
                      score: float | None, comment: str) -> dict[str, Any]:
    if action not in ("revision", "reviewed"):
        raise EducationError(400, "Недопустимое действие")
    with _transaction() as conn:
        submission = _submission(conn, submission_id, teacher_id, True)
        if submission["status"] != "submitted":
            raise EducationError(409, "Работа уже проверена")
        assignment = _assignment(conn, submission["assignment_id"])
        max_score = float(submission["snapshot"]["assignment_specification"]["max_score"])
        if action == "reviewed" and (score is None or not 0 <= score <= max_score):
            raise EducationError(400, "Баллы выходят за допустимые пределы")
        if action == "revision" and score is not None:
            raise EducationError(400, "Возврат на доработку не содержит балл")
        conn.execute("UPDATE edu_submissions SET status=? WHERE id=?", (action, submission_id))
        conn.execute("""INSERT INTO edu_reviews(submission_id,reviewer_id,action,score,comment,created_at)
            VALUES (?,?,?,?,?,?)""", (submission_id, teacher_id, action, score, comment, time.time()))
        notify(conn, submission["student_id"], action, submission_id,
               "Работа проверена" if action == "reviewed" else "Работа возвращена на доработку")
        return _submission(conn, submission_id, teacher_id, True)


def gradebook_rows(group_id: str, teacher_id: int) -> list[dict[str, Any]]:
    with _read_conn() as conn:
        _require_owner(conn, group_id, teacher_id)
        rows = conn.execute("""SELECT u.full_name AS student,u.email,a.id AS assignment_id,
            v.specification_json,s.attempt,s.status,s.submitted_at,r.score,r.comment,r.created_at AS reviewed_at
            FROM edu_submissions s JOIN users u ON u.id=s.student_id
            JOIN edu_assignments a ON a.id=s.assignment_id
            JOIN edu_assignment_versions v ON v.assignment_id=a.id AND v.version=s.assignment_version
            LEFT JOIN edu_reviews r ON r.id=(SELECT MAX(id) FROM edu_reviews WHERE submission_id=s.id)
            WHERE a.group_id=? ORDER BY u.full_name,a.created_at,s.attempt""", (group_id,))
        result = []
        for row in rows:
            item = dict(row)
            item["title"] = json.loads(item.pop("specification_json"))["title"]
            result.append(item)
        return result
