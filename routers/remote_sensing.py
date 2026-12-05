"""Read-only Sentinel-2 pilot routes; unavailable assets never fabricate data."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import sentinel_runtime as sentinel
from sentinel_core import INDEX_BANDS
from studio_core import safe_csv_cell


class PolygonRequest(BaseModel):
    region: str
    period: str
    index: str
    geometry: dict[str, Any]


def register_remote_sensing_routes(app: FastAPI, *, base_dir: str,
                                   load_bundle: Callable[[str], dict[str, Any]]) -> None:
    def bundle(region: str) -> dict:
        if region not in sentinel.MANIFEST["regions"]:
            raise HTTPException(400, "Недоступный регион")
        return load_bundle(region)

    def handle_error(exc: Exception) -> None:
        if isinstance(exc, FileNotFoundError):
            raise HTTPException(503, str(exc)) from exc
        if isinstance(exc, ValueError):
            raise HTTPException(400, str(exc)) from exc
        raise exc

    def page() -> HTMLResponse:
        return HTMLResponse((Path(base_dir) / "remote-sensing.html").read_text(encoding="utf-8"),
                            headers={"Cache-Control": "no-cache, must-revalidate"})

    def catalog() -> dict:
        return {"version": sentinel.MANIFEST["version"], "collection": sentinel.MANIFEST["collection"],
                "license": sentinel.MANIFEST["license"], "method": sentinel.MANIFEST["method"],
                "regions": {region: {period: {key: value for key, value in info.items() if key not in {"filename", "sha256", "bands"}}
                                     | {"available": sentinel.available(region, period)}
                                     for period, info in periods.items()}
                            for region, periods in sentinel.MANIFEST["regions"].items()}}

    def raster(region: str, period: str, mode: str = "natural") -> Response:
        bundle(region)
        try:
            content = sentinel.image(region, period, mode)
        except Exception as exc:
            handle_error(exc)
        return Response(content, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})

    def pixel(region: str, period: str, index: str, lon: float, lat: float) -> dict:
        bundle(region)
        try:
            return sentinel.point(region, period, index, lon, lat)
        except Exception as exc:
            handle_error(exc)

    def diff_image(region: str, first: str, second: str, index: str) -> Response:
        bundle(region)
        try:
            content, metadata = sentinel.difference(region, first, second, index)
        except Exception as exc:
            handle_error(exc)
        return Response(content, media_type="image/png", headers={
            "Cache-Control": "public, max-age=3600",
            "X-GeoAtlas-Joint-Valid-Km2": str(metadata["joint_valid_area_km2"])})

    def comparison(region: str, first: str, second: str, index: str) -> dict:
        bundle(region)
        try:
            _, metadata = sentinel.difference(region, first, second, index)
            return {"region": region, "index": index, **metadata}
        except Exception as exc:
            handle_error(exc)

    def municipal(region: str, period: str, index: str, oktmo: str) -> dict:
        context = bundle(region)
        try:
            return sentinel.municipality(region, period, index, oktmo, context)
        except Exception as exc:
            handle_error(exc)

    def municipal_csv(region: str, period: str, index: str, oktmo: str) -> Response:
        result = municipal(region, period, index, oktmo)
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow(["Регион", "Период", "Дата", "ОКТМО", "Муниципалитет", "Индекс",
                         "Среднее", "Медиана", "P10", "P90", "Покрытие, %", "Валидная площадь, м²", "Площадь в пилоте, м²",
                         *[f"Диапазон {item['from']}…{item['to']}, м²" for item in result["distribution"]],
                         "Исходный продукт", "Фактический шаг сетки, м", "Оговорка"])
        writer.writerow([region, period, result["date"], oktmo, safe_csv_cell(result["municipality"]), index.upper(),
                         result["mean"], result["median"], result["p10"], result["p90"],
                         result["coverage_pct"], result["valid_area_m2"], result["total_area_m2"],
                         *[item["area_m2"] for item in result["distribution"]], "Sentinel-2 L2A",
                         result["pixel_size_m"], "Пилотный участок; не экстраполировать на весь муниципалитет"])
        return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="geoatlas-sentinel-pilot.csv"',
                                 "Cache-Control": "no-store"})

    async def polygon_stats(request: PolygonRequest) -> dict:
        bundle(request.region)
        if len(str(request.geometry)) > 30_000:
            raise HTTPException(400, "Слишком сложный полигон")
        try:
            return await run_in_threadpool(sentinel.polygon, request.region, request.period,
                                           request.index, request.geometry)
        except Exception as exc:
            handle_error(exc)

    app.add_api_route("/remote-sensing", page, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/api/remote-sensing/catalog", catalog, methods=["GET"])
    app.add_api_route("/api/remote-sensing/image", raster, methods=["GET"])
    app.add_api_route("/api/remote-sensing/point", pixel, methods=["GET"])
    app.add_api_route("/api/remote-sensing/difference", diff_image, methods=["GET"])
    app.add_api_route("/api/remote-sensing/comparison", comparison, methods=["GET"])
    app.add_api_route("/api/remote-sensing/municipality", municipal, methods=["GET"])
    app.add_api_route("/api/remote-sensing/municipality.csv", municipal_csv, methods=["GET"])
    app.add_api_route("/api/remote-sensing/polygon", polygon_stats, methods=["POST"])
