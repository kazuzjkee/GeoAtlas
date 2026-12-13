"""Education API using GeoAtlas accounts and the existing CSRF middleware."""

from __future__ import annotations

from collections import OrderedDict, deque
import csv
import io
import json
import math
import os
import threading
import time
from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field, model_validator

import education_store as store
from education_templates import HYDRO_TEMPLATES, TEMPLATES


TEACHER_ROLES = {"teacher", "dean", "admin"}
_INVITE_WINDOW_SEC = 600
_INVITE_MAX_ATTEMPTS = 5
_INVITE_MAX_KEYS = 4096
_invalid_invites: OrderedDict[str, deque[float]] = OrderedDict()
_invalid_invites_lock = threading.Lock()


def _prune_invalid_invites(now: float) -> None:
    """Drop expired invite throttle entries and cap dictionary growth."""
    stale = []
    for key, attempts in _invalid_invites.items():
        while attempts and now - attempts[0] > _INVITE_WINDOW_SEC:
            attempts.popleft()
        if not attempts:
            stale.append(key)
    for key in stale:
        _invalid_invites.pop(key, None)
    while len(_invalid_invites) >= _INVITE_MAX_KEYS:
        _invalid_invites.popitem(last=False)


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    discipline: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)


class GroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    discipline: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    archived: bool | None = None


class InviteCreate(BaseModel):
    ttl_hours: int = Field(default=72, ge=1, le=168)


class InviteJoin(BaseModel):
    token: str = Field(min_length=20, max_length=200)


AssignmentType = Literal["laboratory", "municipality_comparison", "terrain_profile",
                         "worldcover", "thematic_map", "quiz_practicum"]


class AssignmentSpecification(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    goal: str = Field(min_length=1, max_length=1000)
    instruction: str = Field(min_length=1, max_length=5000)
    region: Literal["rostov", "krasnodar"]
    kind: AssignmentType
    opens_at: float | None = None
    due_at: float | None = None
    max_score: float = Field(gt=0, le=1000)
    rubric: str = Field(min_length=1, max_length=3000)
    allow_resubmit: bool = False
    initial_settings: dict[str, Any] = Field(default_factory=dict)
    layers: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def valid_dates(self):
        if not self.title.strip() or not self.goal.strip() or not self.instruction.strip() or not self.rubric.strip():
            raise ValueError("Заполните обязательные поля задания")
        if self.opens_at is not None and not math.isfinite(self.opens_at):
            raise ValueError("Некорректная дата открытия")
        if self.due_at is not None and not math.isfinite(self.due_at):
            raise ValueError("Некорректный срок выполнения")
        if self.opens_at is not None and self.due_at is not None and self.opens_at >= self.due_at:
            raise ValueError("Срок выполнения должен быть позже даты открытия")
        if not math.isfinite(self.max_score):
            raise ValueError("Некорректный максимальный балл")
        allowed_layers = {"boundaries", "centers", "settlements", "rivers", "basins", "water", "stats",
                          "hypsometric", "slope", "aspect", "tri", "relief", "worldcover",
                          "contours", "spotHeights", "sentinel"}
        if any(layer not in allowed_layers for layer in self.layers):
            raise ValueError("Неизвестный картографический слой")
        if len(json.dumps(self.initial_settings).encode("utf-8")) > 8192:
            raise ValueError("Начальные настройки слишком велики")
        objects = self.initial_settings.get("objects", [])
        if not isinstance(objects, list) or len(objects) > 20:
            raise ValueError("Некорректный набор исходных объектов")
        if objects:
            import lab_engine
            for feature in objects:
                if not isinstance(feature, dict) or feature.get("type") != "Feature":
                    raise ValueError("Исходный объект должен быть GeoJSON Feature")
                lab_engine.validate_geometry(feature.get("geometry"))
        return self


class SubmissionCreate(BaseModel):
    project_id: int = Field(gt=0)
    description: str = Field(default="", max_length=3000)


class ReviewCreate(BaseModel):
    action: Literal["revision", "reviewed"]
    score: float | None = None
    comment: str = Field(default="", max_length=3000)


def _account(user: dict[str, Any]) -> int:
    if user.get("id") is None:
        raise HTTPException(403, "Для учебных заданий войдите через личный аккаунт")
    return int(user["id"])


def _teacher(user: dict[str, Any]) -> int:
    user_id = _account(user)
    if user.get("role") not in TEACHER_ROLES:
        raise HTTPException(403, "Нужна роль преподавателя")
    return user_id


def _student(user: dict[str, Any]) -> int:
    user_id = _account(user)
    if user.get("role") != "student":
        raise HTTPException(403, "Нужна роль студента")
    return user_id


def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except store.EducationError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def register_education_routes(app: FastAPI, *, base_dir: str,
                              require_authenticated_user: Callable[..., dict[str, Any]]) -> None:
    auth = Depends(require_authenticated_user)

    def page() -> HTMLResponse:
        with open(os.path.join(base_dir, "education.html"), encoding="utf-8") as file:
            return HTMLResponse(file.read(), headers={"Cache-Control": "no-cache, must-revalidate"})

    def groups(user: dict[str, Any] = auth) -> dict[str, Any]:
        user_id = _account(user)
        return {"groups": store.list_groups(user_id, user.get("role") in TEACHER_ROLES)}

    def create_group(req: GroupCreate, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"group": store.create_group(_teacher(user), req.name.strip(), req.discipline.strip(), req.description.strip())}

    def group(group_id: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"group": _call(store.group_detail, group_id, _account(user), user.get("role") in TEACHER_ROLES)}

    def update_group(group_id: str, req: GroupUpdate, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"group": _call(store.update_group, group_id, _teacher(user),
                                name=req.name.strip() if req.name is not None else None,
                                discipline=req.discipline.strip() if req.discipline is not None else None,
                                description=req.description.strip() if req.description is not None else None,
                                archived=req.archived)}

    def create_invite(group_id: str, req: InviteCreate, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"invite": _call(store.create_invite, group_id, _teacher(user), req.ttl_hours)}

    def invites(group_id: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"invites": _call(store.list_invites, group_id, _teacher(user))}

    def revoke_invite(group_id: str, invite_id: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        _call(store.revoke_invite, group_id, invite_id, _teacher(user))
        return {"revoked": True}

    def join(req: InviteJoin, request: Request, user: dict[str, Any] = auth) -> dict[str, Any]:
        user_id = _student(user)
        client = request.client.host if request.client else "unknown"
        now = time.time()
        with _invalid_invites_lock:
            _prune_invalid_invites(now)
            attempts = _invalid_invites.get(client)
            if attempts is not None:
                _invalid_invites.move_to_end(client)
                if len(attempts) >= _INVITE_MAX_ATTEMPTS:
                    raise HTTPException(429, "Слишком много неверных приглашений")
        try:
            return {"group": store.join_by_invite(user_id, req.token)}
        except store.EducationError as exc:
            with _invalid_invites_lock:
                _prune_invalid_invites(now)
                attempts = _invalid_invites.setdefault(client, deque(maxlen=_INVITE_MAX_ATTEMPTS))
                _invalid_invites.move_to_end(client)
                attempts.append(now)
            raise HTTPException(exc.status, str(exc)) from exc

    def remove_member(group_id: str, member_id: int, user: dict[str, Any] = auth) -> dict[str, Any]:
        _call(store.remove_member, group_id, member_id, _account(user), user.get("role") in TEACHER_ROLES)
        return {"removed": True}

    def my_notifications(user: dict[str, Any] = auth) -> dict[str, Any]:
        return store.notifications(_account(user))

    def read_notification(notification_id: int, user: dict[str, Any] = auth) -> dict[str, Any]:
        _call(store.mark_notification_read, _account(user), notification_id)
        return {"read": True}

    def assignments(group_id: str | None = None, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"assignments": store.list_assignments(_account(user), user.get("role") in TEACHER_ROLES, group_id)}

    def group_assignments(group_id: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        return assignments(group_id=group_id, user=user)

    def pinned_specification(req):
        from geo_statistics import published
        spec = req.model_dump()
        for tool in ("timeline", "studio"):
            context = spec["initial_settings"].get(tool)
            if not isinstance(context, dict):
                continue
            key = context.get("indicator")
            if not isinstance(key, str) or not key.startswith("stat_"):
                continue
            version = context.get("datasetVersion")
            if version is not None and (type(version) is not int or not 0 < version < 2**63):
                raise HTTPException(422, "Некорректная версия статистики")
            item = published(req.region, indicator=key, version=version, metadata_only=True)[0].get(key)
            if not item or (tool == "timeline" and (not item["comparable"] or len(item["years"]) < 2)):
                raise HTTPException(422, "Показатель недоступен для этого задания")
            context["datasetVersion"] = item["dataset_version"]
        return spec

    def create_assignment(group_id: str, req: AssignmentSpecification,
                          user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"assignment": _call(store.create_assignment, group_id, _teacher(user), pinned_specification(req))}

    def assignment(assignment_id: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"assignment": _call(store.assignment_detail, assignment_id, _account(user),
                                    user.get("role") in TEACHER_ROLES)}

    def update_assignment(assignment_id: str, req: AssignmentSpecification,
                          user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"assignment": _call(store.update_assignment, assignment_id, _teacher(user), pinned_specification(req))}

    def assignment_status(assignment_id: str, status: Literal["published", "archived"],
                          user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"assignment": _call(store.set_assignment_status, assignment_id, _teacher(user), status)}

    def create_submission(assignment_id: str, req: SubmissionCreate,
                          user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"submission": _call(store.submit_project, assignment_id, _student(user),
                                     req.project_id, req.description.strip())}

    def save_work(assignment_id: str, req: SubmissionCreate,
                  user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"work": _call(store.save_work, assignment_id, _student(user), req.project_id)}

    def submissions(assignment_id: str | None = None, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"submissions": store.list_submissions(_account(user), user.get("role") in TEACHER_ROLES,
                                                       assignment_id)}

    def submission(submission_id: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        return {"submission": _call(store.submission_detail, submission_id, _account(user),
                                    user.get("role") in TEACHER_ROLES)}

    def review(submission_id: str, req: ReviewCreate, user: dict[str, Any] = auth) -> dict[str, Any]:
        if req.score is not None and not math.isfinite(req.score):
            raise HTTPException(400, "Некорректный балл")
        return {"submission": _call(store.review_submission, submission_id, _teacher(user),
                                    req.action, req.score, req.comment.strip())}

    def templates(user: dict[str, Any] = auth) -> dict[str, Any]:
        _teacher(user)
        import hydrology_runtime
        return {"templates": TEMPLATES + (HYDRO_TEMPLATES if hydrology_runtime.enabled() else [])}

    def gradebook(group_id: str, user: dict[str, Any] = auth) -> Response:
        rows = _call(store.gradebook_rows, group_id, _teacher(user))
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";")
        writer.writerow(["Студент", "Email", "Задание", "Попытка", "Статус", "Дата отправки",
                         "Балл", "Дата проверки", "Комментарий"])

        def safe(value: Any) -> Any:
            if not isinstance(value, str):
                return value
            return "'" + value if value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else value

        for row in rows:
            writer.writerow([safe(row["student"]), safe(row["email"]), safe(row["title"]),
                             row["attempt"], row["status"],
                             time.strftime("%Y-%m-%d %H:%M", time.gmtime(row["submitted_at"])),
                             row["score"] if row["score"] is not None else "",
                             time.strftime("%Y-%m-%d %H:%M", time.gmtime(row["reviewed_at"])) if row["reviewed_at"] else "",
                             safe(row["comment"] or "")])
        return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="geoatlas-gradebook.csv"'})

    app.add_api_route("/education", page, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/api/education/groups", groups, methods=["GET"])
    app.add_api_route("/api/education/groups", create_group, methods=["POST"])
    app.add_api_route("/api/education/groups/{group_id}", group, methods=["GET"])
    app.add_api_route("/api/education/groups/{group_id}", update_group, methods=["PATCH"])
    app.add_api_route("/api/education/groups/{group_id}/invites", invites, methods=["GET"])
    app.add_api_route("/api/education/groups/{group_id}/invites", create_invite, methods=["POST"])
    app.add_api_route("/api/education/groups/{group_id}/invites/{invite_id}", revoke_invite, methods=["DELETE"])
    app.add_api_route("/api/education/join", join, methods=["POST"])
    app.add_api_route("/api/education/groups/{group_id}/members/{member_id}", remove_member, methods=["DELETE"])
    app.add_api_route("/api/education/notifications", my_notifications, methods=["GET"])
    app.add_api_route("/api/education/notifications/{notification_id}/read", read_notification, methods=["POST"])
    app.add_api_route("/api/education/assignments", assignments, methods=["GET"])
    app.add_api_route("/api/education/groups/{group_id}/assignments", group_assignments, methods=["GET"])
    app.add_api_route("/api/education/groups/{group_id}/assignments", create_assignment, methods=["POST"])
    app.add_api_route("/api/education/assignments/{assignment_id}", assignment, methods=["GET"])
    app.add_api_route("/api/education/assignments/{assignment_id}", update_assignment, methods=["PUT"])
    app.add_api_route("/api/education/assignments/{assignment_id}/status", assignment_status, methods=["PATCH"])
    app.add_api_route("/api/education/assignments/{assignment_id}/submissions", create_submission, methods=["POST"])
    app.add_api_route("/api/education/assignments/{assignment_id}/work", save_work, methods=["PUT"])
    app.add_api_route("/api/education/submissions", submissions, methods=["GET"])
    app.add_api_route("/api/education/submissions/{submission_id}", submission, methods=["GET"])
    app.add_api_route("/api/education/submissions/{submission_id}/review", review, methods=["POST"])
    app.add_api_route("/api/education/templates", templates, methods=["GET"])
    app.add_api_route("/api/education/groups/{group_id}/gradebook.csv", gradebook, methods=["GET"])
