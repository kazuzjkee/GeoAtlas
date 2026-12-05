"""Optional educational watershed analysis; licensed assets are never bundled."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import hydrology_runtime as hydro


class IntersectionRequest(BaseModel):
    geometry: dict


def register_hydrology_routes(app: FastAPI, *, base_dir: str,
                              load_bundle: Callable[[str], dict]) -> None:
    def respond_error(exc: Exception) -> None:
        if isinstance(exc, FileNotFoundError):
            raise HTTPException(503, str(exc)) from exc
        if isinstance(exc, KeyError):
            raise HTTPException(404, str(exc)) from exc
        if isinstance(exc, ValueError):
            raise HTTPException(400, str(exc)) from exc
        raise exc

    def page() -> HTMLResponse:
        return HTMLResponse((Path(base_dir) / "hydrology.html").read_text(encoding="utf-8"),
                            headers={"Cache-Control": "no-cache, must-revalidate"})

    def catalog() -> dict:
        try:
            return hydro.catalog()
        except Exception as exc:
            respond_error(exc)

    def layer(region: str, kind: str) -> dict:
        try:
            return hydro.region_layer(region, kind)
        except Exception as exc:
            respond_error(exc)

    async def basin(region: str, identifier: int, geometry: bool = False) -> dict:
        try:
            return await run_in_threadpool(hydro.basin, region, identifier, include_geometry=geometry)
        except Exception as exc:
            respond_error(exc)

    async def context(region: str, identifier: int) -> dict:
        try:
            if region not in hydro.REGIONS:
                raise ValueError("Недоступный регион")
            bundle = load_bundle(region)
            wc_path = Path(base_dir) / "public/maps/worldcover_tiles.mbtiles"
            return await run_in_threadpool(hydro.basin_context, region, identifier, bundle, wc_path)
        except Exception as exc:
            respond_error(exc)

    async def water_index(region: str, identifier: int, period: str = "summer", index: str = "ndwi",
                          threshold: float = 0.0, compare_period: str | None = None) -> dict:
        try:
            return await run_in_threadpool(hydro.basin_water_index, region, identifier, period,
                                           index, threshold, compare_period)
        except Exception as exc:
            respond_error(exc)

    async def intersection(region: str, identifier: int, request: IntersectionRequest) -> dict:
        try:
            return await run_in_threadpool(hydro.intersect_basin, region, identifier, request.geometry)
        except Exception as exc:
            respond_error(exc)

    def river(region: str, identifier: int, geometry: bool = False) -> dict:
        try:
            return hydro.river(region, identifier, include_geometry=geometry)
        except Exception as exc:
            respond_error(exc)

    async def profile(region: str, identifier: int) -> dict:
        try:
            return await run_in_threadpool(hydro.river_profile, region, identifier)
        except Exception as exc:
            respond_error(exc)

    async def basin_csv(region: str, identifier: int) -> Response:
        value = await basin(region, identifier)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";")
        writer.writerow(["Регион", "HYBAS_ID", "PFAF_ID", "Площадь полного вышележащего бассейна, км²",
                         "Периметр, км", "Коэффициент компактности", "Длина сети HydroRIVERS, км",
                         "Густота сети, км/км²", "Исходное разрешение", "Методика", "Ограничение"])
        writer.writerow([region, identifier, value["pfaf_id"], value["geometry_area_km2"],
                         value["geometry_perimeter_km"], value["compactness_gravelius"],
                         value["river_length_km"], value["river_density_km_per_km2"],
                         value["source_resolution"], value["river_density_method"],
                         "Модельная сеть и бассейны HydroSHEDS v1; не расход воды и не прогноз затопления"])
        return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="geoatlas-hydro-basin.csv"',
                                 "Cache-Control": "no-store"})

    async def profile_csv(region: str, identifier: int) -> Response:
        value = await profile(region, identifier)
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";")
        writer.writerow(["HYRIV_ID", "Расстояние вдоль реки, м", "Широта", "Долгота", "Высота поверхности DSM, м",
                         "Источник", "Фактический веб-масштаб DEM"])
        for item in value["samples"]:
            writer.writerow([identifier, item["distance_m"], item["lat"], item["lon"],
                             item["elevation_m"] if item["elevation_m"] is not None else "",
                             value["source"], value["dem_web_maxzoom"]])
        return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="geoatlas-hydro-profile.csv"',
                                 "Cache-Control": "no-store"})

    app.add_api_route("/hydrology", page, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/api/hydrology/catalog", catalog, methods=["GET"])
    app.add_api_route("/api/hydrology/{region}/layers/{kind}", layer, methods=["GET"])
    app.add_api_route("/api/hydrology/{region}/basins/{identifier}.csv", basin_csv, methods=["GET"])
    app.add_api_route("/api/hydrology/{region}/basins/{identifier}/context", context, methods=["GET"])
    app.add_api_route("/api/hydrology/{region}/basins/{identifier}/water-index", water_index, methods=["GET"])
    app.add_api_route("/api/hydrology/{region}/basins/{identifier}/intersection", intersection, methods=["POST"])
    app.add_api_route("/api/hydrology/{region}/basins/{identifier}", basin, methods=["GET"])
    app.add_api_route("/api/hydrology/{region}/rivers/{identifier}", river, methods=["GET"])
    app.add_api_route("/api/hydrology/{region}/rivers/{identifier}/profile", profile, methods=["GET"])
    app.add_api_route("/api/hydrology/{region}/rivers/{identifier}/profile.csv", profile_csv, methods=["GET"])
