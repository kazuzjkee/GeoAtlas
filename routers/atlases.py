"""Modular router for GeoAtlas 3.0 Educational Atlases (`/atlases`, `/api/atlases/*`)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import atlas_store as store

TEACHER_ROLES = {"teacher", "dean", "admin"}


class AtlasCreateUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    discipline: str = Field(default="География", max_length=120)
    region: str = "rostov"
    category: str = "regional"
    description: str = Field(default="", max_length=2000)
    goals: str = Field(default="", max_length=2000)
    chapters: list[dict[str, Any]] = Field(default_factory=list)
    expected_rev: int | None = None


class AtlasPublishRequest(BaseModel):
    visibility: str = "published"


class AtlasArchiveRequest(BaseModel):
    archived: bool = True


class AtlasAssignRequest(BaseModel):
    group_id: str = Field(min_length=1, max_length=64)
    atlas_version: int | None = None
    chapter_ids: list[str] = Field(default_factory=list)
    linked_assignment_ids: list[str] = Field(default_factory=list)
    due_at: float | None = None


class ChapterProgressRequest(BaseModel):
    viewed: bool = True
    self_completed: bool | None = None


def register_atlas_routes(
    app: FastAPI,
    *,
    base_dir: str,
    require_authenticated_user: Callable[..., dict[str, Any]],
    get_optional_user: Callable[[Request], dict[str, Any] | None],
) -> None:
    """Register `/atlases` page and `/api/atlases/*` endpoints via `add_api_route`."""
    auth = Depends(require_authenticated_user)
    opt_auth = Depends(get_optional_user)

    def _teacher(user: dict[str, Any]) -> dict[str, Any]:
        if user.get("role") not in TEACHER_ROLES or user.get("id") is None:
            raise HTTPException(403, "Доступно только преподавателю или администратору")
        return user

    def _require_pd_allowed(user: dict[str, Any]) -> None:
        import legal_store
        try:
            legal_store.require_pd_processing_allowed(int(user["id"]))
        except legal_store.LegalError as exc:
            raise HTTPException(exc.status, str(exc)) from exc

    def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except store.AtlasError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    def atlases_page() -> HTMLResponse:
        html_path = Path(base_dir) / "atlases.html"
        if html_path.is_file():
            return HTMLResponse(
                html_path.read_text(encoding="utf-8"),
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )
        return HTMLResponse("<h1>Учебные атласы GeoAtlas</h1>", status_code=200)

    def api_library(
        q: str = "",
        discipline: str = "",
        region: str = "",
        category: str = "",
        scope: str = "all",
        user: dict[str, Any] | None = opt_auth,
    ) -> dict[str, Any]:
        items = _call(
            store.list_library,
            user,
            q=q,
            discipline=discipline,
            region=region,
            category=category,
            scope=scope,
        )
        return {"atlases": items}

    def api_assigned_me(user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        return {"assigned": _call(store.list_student_assigned_atlases, int(user["id"]))}

    def api_create(req: AtlasCreateUpdate, user: dict[str, Any] = auth) -> dict[str, Any]:
        _teacher(user)
        _require_pd_allowed(user)
        return {"atlas": _call(store.create_atlas, int(user["id"]), req.model_dump())}

    def api_detail(atlas_id: str, user: dict[str, Any] | None = opt_auth) -> dict[str, Any]:
        return {"atlas": _call(store.get_atlas_detail, user, atlas_id)}

    def api_update(atlas_id: str, req: AtlasCreateUpdate, user: dict[str, Any] = auth) -> dict[str, Any]:
        _teacher(user)
        _require_pd_allowed(user)
        return {
            "atlas": _call(
                store.update_atlas_draft,
                int(user["id"]),
                atlas_id,
                req.model_dump(),
                expected_rev=req.expected_rev,
            )
        }

    def api_publish(atlas_id: str, req: AtlasPublishRequest, user: dict[str, Any] = auth) -> dict[str, Any]:
        _teacher(user)
        _require_pd_allowed(user)
        return {"atlas": _call(store.publish_atlas, int(user["id"]), atlas_id, visibility=req.visibility)}

    def api_archive(atlas_id: str, req: AtlasArchiveRequest, user: dict[str, Any] = auth) -> dict[str, Any]:
        _teacher(user)
        return {"atlas": _call(store.archive_atlas, int(user["id"]), atlas_id, archived=req.archived)}

    def api_clone(atlas_id: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        _teacher(user)
        _require_pd_allowed(user)
        return {"atlas": _call(store.clone_atlas, int(user["id"]), atlas_id)}

    def api_version(atlas_id: str, version: int, user: dict[str, Any] | None = opt_auth) -> dict[str, Any]:
        return _call(store.get_atlas_version, user, atlas_id, version)

    def api_assign(atlas_id: str, req: AtlasAssignRequest, user: dict[str, Any] = auth) -> dict[str, Any]:
        _teacher(user)
        return {
            "assignment": _call(
                store.assign_atlas_to_group,
                int(user["id"]),
                atlas_id,
                req.group_id,
                atlas_version=req.atlas_version,
                chapter_ids=req.chapter_ids,
                linked_assignment_ids=req.linked_assignment_ids,
                due_at=req.due_at,
            )
        }

    def api_progress(atlas_id: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        _teacher(user)
        return {"groups": _call(store.get_atlas_group_progress, int(user["id"]), atlas_id)}

    def api_chapter_progress(
        atlas_id: str,
        version: int,
        chapter_id: str,
        req: ChapterProgressRequest,
        user: dict[str, Any] = auth,
    ) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        return {
            "progress": _call(
                store.record_chapter_progress,
                int(user["id"]),
                atlas_id,
                version,
                chapter_id,
                viewed=req.viewed,
                self_completed=req.self_completed,
            )
        }

    app.add_api_route("/atlases", atlases_page, methods=["GET"], response_class=HTMLResponse, response_model=None)
    app.add_api_route("/api/atlases", api_library, methods=["GET"])
    app.add_api_route("/api/atlases/assigned/me", api_assigned_me, methods=["GET"])
    app.add_api_route("/api/atlases", api_create, methods=["POST"])
    app.add_api_route("/api/atlases/{atlas_id}", api_detail, methods=["GET"])
    app.add_api_route("/api/atlases/{atlas_id}", api_update, methods=["PUT"])
    app.add_api_route("/api/atlases/{atlas_id}/publish", api_publish, methods=["POST"])
    app.add_api_route("/api/atlases/{atlas_id}/archive", api_archive, methods=["POST"])
    app.add_api_route("/api/atlases/{atlas_id}/clone", api_clone, methods=["POST"])
    app.add_api_route("/api/atlases/{atlas_id}/versions/{version}", api_version, methods=["GET"])
    app.add_api_route("/api/atlases/{atlas_id}/assign", api_assign, methods=["POST"])
    app.add_api_route("/api/atlases/{atlas_id}/progress", api_progress, methods=["GET"])
    app.add_api_route(
        "/api/atlases/{atlas_id}/versions/{version}/chapters/{chapter_id}/progress",
        api_chapter_progress,
        methods=["PUT"],
    )
