"""Modular router for GeoAtlas Spatial Laboratory (`/laboratory`, `/api/laboratory/*`)."""

import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import db
import terrain


class LabBufferRequest(BaseModel):
    geometry: Dict[str, Any]
    radius_m: float


class LabAnalyzeRequest(BaseModel):
    region: str
    geometry: Dict[str, Any]


class LabProjectRequest(BaseModel):
    title: str
    description: str = ""
    region: str = "rostov"
    state: Optional[Dict[str, Any]] = None


def _account(user: Dict[str, Any]) -> int:
    if user.get("id") is None:
        raise HTTPException(status_code=403, detail="Для сохранения исследований войдите через личный аккаунт")
    return int(user["id"])


def register_laboratory_routes(
    app: FastAPI,
    *,
    base_dir: str,
    require_authenticated_user: Callable[..., Dict[str, Any]],
    load_analytics_region_bundle: Callable[[str], Dict[str, Any]],
    load_terrain_municipal_stats: Callable[[], Dict[str, Any]],
) -> None:
    """Register `/laboratory` page and `/api/laboratory/*` endpoints via `add_api_route`."""

    def laboratory_page() -> HTMLResponse:
        html_path = os.path.join(base_dir, "laboratory.html")
        if os.path.exists(html_path):
            with open(html_path, "r", encoding="utf-8") as f:
                return HTMLResponse(content=f.read(), headers={"Cache-Control": "no-cache, must-revalidate"})
        return HTMLResponse("<h1>Пространственная лаборатория GeoAtlas</h1>", status_code=200)

    def api_lab_settlements(region: str) -> Dict[str, Any]:
        if region not in terrain.REGIONS:
            raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
        import lab_engine
        items = lab_engine.load_settlements(region)
        return {"region": region, "count": len(items), "settlements": items, "source": "OpenStreetMap (ODbL 1.0)"}

    def api_lab_buffer(req: LabBufferRequest) -> Dict[str, Any]:
        import lab_engine
        try:
            return lab_engine.build_buffer(req.geometry, req.radius_m)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def api_lab_analyze(req: LabAnalyzeRequest) -> Dict[str, Any]:
        if req.region not in terrain.REGIONS:
            raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
        import lab_engine
        try:
            bundle = load_analytics_region_bundle(req.region)
            wc_path = Path(base_dir) / "public" / "maps" / "worldcover_tiles.mbtiles"
            return lab_engine.analyze_territory(req.region, req.geometry, bundle, wc_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def api_lab_compare(items: str) -> Dict[str, Any]:
        import lab_engine
        parsed: list[tuple[str, str]] = []
        for token in [t.strip() for t in items.split(",") if t.strip()]:
            if ":" not in token:
                raise HTTPException(status_code=400, detail="Формат параметра items: region:oktmo,...")
            reg, oktmo = token.split(":", 1)
            if reg not in terrain.REGIONS or not oktmo.isdigit():
                raise HTTPException(status_code=400, detail=f"Некорректный идентификатор территории: {token}")
            if (reg, oktmo) not in parsed:
                parsed.append((reg, oktmo))
        try:
            from geo_statistics import overlay
            bundles = {reg: overlay(load_analytics_region_bundle(reg)) for reg in {r for r, _ in parsed}}
            lc_path = Path(base_dir) / "public" / "maps" / "land_cover_summary.json"
            lc_summary = json.loads(lc_path.read_text(encoding="utf-8")) if lc_path.is_file() else {}
            terrain_stats = load_terrain_municipal_stats()
            return lab_engine.compare_municipalities(parsed, bundles, lc_summary, terrain_stats)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def api_lab_projects_list(user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
        return {"projects": db.list_lab_projects(_account(user))}

    def api_lab_project_get(project_id: int, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
        proj = db.get_lab_project(_account(user), project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Исследование не найдено")
        return {"project": proj}

    def api_lab_project_create(req: LabProjectRequest, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
        import lab_engine
        import legal_store
        from studio_core import validate_studio_state
        user_id = _account(user)
        try:
            legal_store.require_pd_processing_allowed(user_id)
        except legal_store.LegalError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        title = lab_engine.sanitize_text(req.title, 120)
        if not title:
            raise HTTPException(status_code=400, detail="Укажите название исследования")
        desc = lab_engine.sanitize_text(req.description, 500)
        reg = req.region if req.region in terrain.REGIONS else "rostov"
        try:
            state = dict(req.state or {})
            if "studio" in state:
                validate_studio_state(state, reg, set(load_analytics_region_bundle(reg)["territories"]))
            if "hydrology" in state:
                import hydrology_runtime
                state["hydrology"] = hydrology_runtime.canonical_project_state(reg, state["hydrology"])
            proj = db.create_lab_project(user_id, title, desc, reg, state)
            return {"project": proj}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def api_lab_project_update(project_id: int, req: LabProjectRequest, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
        import lab_engine
        import legal_store
        from studio_core import validate_studio_state
        user_id = _account(user)
        try:
            legal_store.require_pd_processing_allowed(user_id)
        except legal_store.LegalError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        title = lab_engine.sanitize_text(req.title, 120)
        if not title:
            raise HTTPException(status_code=400, detail="Укажите название исследования")
        desc = lab_engine.sanitize_text(req.description, 500)
        reg = req.region if req.region in terrain.REGIONS else "rostov"
        try:
            state = dict(req.state or {})
            if "studio" in state:
                validate_studio_state(state, reg, set(load_analytics_region_bundle(reg)["territories"]))
            if "hydrology" in state:
                import hydrology_runtime
                state["hydrology"] = hydrology_runtime.canonical_project_state(reg, state["hydrology"])
            proj = db.update_lab_project(user_id, project_id, title, desc, reg, state)
            if not proj:
                raise HTTPException(status_code=404, detail="Исследование не найдено")
            return {"project": proj}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    def api_lab_project_delete(project_id: int, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
        deleted = db.delete_lab_project(_account(user), project_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Исследование не найдено")
        return {"deleted": True}

    app.add_api_route("/laboratory", laboratory_page, methods=["GET"], response_class=HTMLResponse, response_model=None)
    app.add_api_route("/api/laboratory/settlements", api_lab_settlements, methods=["GET"])
    app.add_api_route("/api/laboratory/spatial/buffer", api_lab_buffer, methods=["POST"])
    app.add_api_route("/api/laboratory/spatial/analyze", api_lab_analyze, methods=["POST"])
    app.add_api_route("/api/laboratory/compare", api_lab_compare, methods=["GET"])
    app.add_api_route("/api/laboratory/projects", api_lab_projects_list, methods=["GET"])
    app.add_api_route("/api/laboratory/projects/{project_id}", api_lab_project_get, methods=["GET"])
    app.add_api_route("/api/laboratory/projects", api_lab_project_create, methods=["POST"])
    app.add_api_route("/api/laboratory/projects/{project_id}", api_lab_project_update, methods=["PUT"])
    app.add_api_route("/api/laboratory/projects/{project_id}", api_lab_project_delete, methods=["DELETE"])
