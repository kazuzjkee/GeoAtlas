"""Map Studio import/export. Statistics remain in the existing source datasets."""

from __future__ import annotations

import csv
from functools import lru_cache
import io
import json
import os
import threading
from typing import Any, Callable

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from studio_core import MAX_CSV_BYTES, classify, finite, parse_csv, safe_csv_cell


class ExportRequest(BaseModel):
    region: str
    title: str = Field(max_length=160)
    indicator: str = Field(max_length=100)
    unit: str = Field(max_length=80)
    year: str = Field(max_length=20)
    source: str = Field(max_length=500)
    values: dict[str, float | None]


class ClassificationRequest(BaseModel):
    values: list[float | None] = Field(max_length=200)
    method: str = "equal"
    bins: int = 5
    manual: list[float] | None = None
    center: float | None = None


def _interior_anchor(geojson: dict[str, Any]) -> dict[str, Any] | None:
    from shapely.geometry import shape
    from shapely.ops import polylabel

    geometry = shape(geojson)
    if geometry.is_empty or not geometry.is_valid or geometry.geom_type not in {"Polygon", "MultiPolygon"}:
        return None
    polygon = max(geometry.geoms, key=lambda part: part.area) if geometry.geom_type == "MultiPolygon" else geometry
    point = polylabel(polygon, tolerance=0.0005)
    if not polygon.covers(point):
        point = polygon.representative_point()
    return {"coordinates": [point.x, point.y], "clearance_deg": point.distance(polygon.boundary)}


@lru_cache(maxsize=4)
def _cached_studio_overlays(map_dir: str, region: str, meta_mtime_ns: int) -> dict[str, Any]:
    with open(os.path.join(map_dir, f"{region}_meta.json"), encoding="utf-8") as source:
        metadata = json.load(source)
    hydro = {}
    for kind in ("rivers", "water_bodies"):
        prefix = f"{region}_{kind}_"
        filename = next((name for name in sorted(os.listdir(map_dir))
                         if name.startswith(prefix) and name.endswith(".geojson.gz")), None)
        if filename:
            hydro[kind] = f"/public/maps/{filename[:-3]}"
    centers = [
        {"name": item.get("name"), "lat": item.get("lat"), "lon": item.get("lon")}
        for item in metadata.get("EMBEDDED_CENTERS", [])
        if isinstance(item.get("lat"), (int, float)) and isinstance(item.get("lon"), (int, float))
    ]
    return {"region": region, "hydro_urls": hydro, "centers": centers}


def register_studio_routes(app: FastAPI, *, base_dir: str,
                           load_bundle: Callable[[str], dict[str, Any]],
                           load_terrain_stats: Callable[[], dict[str, Any]]) -> None:
    def bundle_for(region: str) -> dict[str, Any]:
        if region not in {"rostov", "krasnodar"}:
            raise HTTPException(400, "Недоступный регион")
        return load_bundle(region)

    def page() -> HTMLResponse:
        with open(os.path.join(base_dir, "studio.html"), encoding="utf-8") as source:
            return HTMLResponse(source.read(), headers={"Cache-Control": "no-cache, must-revalidate"})

    def terrain_data(region: str) -> dict[str, Any]:
        bundle_for(region)
        content = load_terrain_stats()
        block = (content.get("regions") or {}).get(region) or {}
        return {"region": region, "methodology": content.get("methodology") or {},
                "municipalities": block.get("municipalities") or {}}

    def overlays(region: str) -> dict[str, Any]:
        bundle_for(region)
        map_dir = os.path.join(base_dir, "public", "maps")
        meta_path = os.path.join(map_dir, f"{region}_meta.json")
        return _cached_studio_overlays(map_dir, region, os.stat(meta_path).st_mtime_ns)

    _anchors_lock = threading.Lock()
    _anchors_cache: dict[tuple[str, int, int], dict[str, Any]] = {}

    def anchors(region: str) -> dict[str, Any]:
        bundle = bundle_for(region)
        features = bundle["features"]
        key = (region, id(bundle), len(features))
        with _anchors_lock:
            cached = _anchors_cache.get(key)
        if cached is not None:
            return cached
        points = {}
        for item in features:
            if item["geometry_error"] or not item["oktmo"] or not item["geojson"]:
                continue
            anchor = _interior_anchor(item["geojson"])
            if anchor:
                points[item["oktmo"]] = anchor
        result = {"region": region, "points": points}
        with _anchors_lock:
            if len(_anchors_cache) > 8:
                _anchors_cache.clear()
            _anchors_cache[key] = result
        return result

    async def import_csv(region: str = Form(...), column: str = Form(...),
                         file: UploadFile = File(...)) -> dict[str, Any]:
        bundle = bundle_for(region)
        content = await file.read(MAX_CSV_BYTES + 1)
        try:
            result = await run_in_threadpool(parse_csv, content, set(bundle["territories"]), column)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"region": region, **result}

    def checked(req: ExportRequest) -> tuple[dict[str, Any], dict[str, float | None]]:
        bundle = bundle_for(req.region)
        if len(req.values) > len(bundle["territories"]) or any(
            code not in bundle["territories"] or
            (value is not None and finite(value) is None)
            for code, value in req.values.items()
        ):
            raise HTTPException(400, "Некорректные значения или ОКТМО")
        return bundle, req.values

    def export_csv(req: ExportRequest) -> Response:
        bundle, values = checked(req)
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow(["Регион", "ОКТМО", "Муниципалитет", "Показатель", "Год",
                         "Значение", "Единица", "Источник", "Границы"])
        for code, territory in bundle["territories"].items():
            value = values.get(code)
            writer.writerow([safe_csv_cell(bundle["region_title"]), code,
                             safe_csv_cell(territory["name"]), safe_csv_cell(req.title),
                             safe_csv_cell(req.year), "" if value is None else value,
                             safe_csv_cell(req.unit), safe_csv_cell(req.source),
                             "Современные муниципальные границы"])
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="geoatlas-studio.csv"',
                                 "Cache-Control": "no-store"})

    def export_geojson(req: ExportRequest) -> Response:
        bundle, values = checked(req)
        features = []
        for item in bundle["features"]:
            code = item["oktmo"]
            if not code or item["geometry_error"] or not item["geojson"]:
                continue
            features.append({"type": "Feature", "geometry": item["geojson"],
                             "properties": {"oktmo": code, "name": bundle["territories"][code]["name"],
                                            "indicator": req.indicator, "year": req.year,
                                            "value": values.get(code), "unit": req.unit}})
        payload = {"type": "FeatureCollection", "features": features,
                   "metadata": {"region": req.region, "indicator": req.indicator,
                                "year": req.year, "unit": req.unit, "source": req.source,
                                "boundaries": "Современные муниципальные границы"}}
        return Response(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                        media_type="application/geo+json",
                        headers={"Content-Disposition": 'attachment; filename="geoatlas-studio.geojson"',
                                 "Cache-Control": "no-store"})

    def classification(req: ClassificationRequest) -> dict[str, Any]:
        try:
            limits = classify(req.values, req.method, req.bins, req.manual, req.center)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"limits": limits, "method": req.method, "observations": sum(v is not None for v in req.values)}

    app.add_api_route("/studio", page, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/api/studio/terrain", terrain_data, methods=["GET"])
    app.add_api_route("/api/studio/overlays", overlays, methods=["GET"])
    app.add_api_route("/api/studio/anchors", anchors, methods=["GET"])
    app.add_api_route("/api/studio/classify", classification, methods=["POST"])
    app.add_api_route("/api/studio/import", import_csv, methods=["POST"])
    app.add_api_route("/api/studio/export.csv", export_csv, methods=["POST"])
    app.add_api_route("/api/studio/export.geojson", export_geojson, methods=["POST"])
