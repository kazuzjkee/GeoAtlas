"""Compact Time Atlas API backed by the existing municipal passport bundle."""

from __future__ import annotations

import csv
import io
import os
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response

from geo_statistics import overlay
from timeline_core import EXCLUDED_YEARS, aggregate, change, finite


def _safe_csv(value: object) -> object:
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else text


def register_timeline_routes(app: FastAPI, *, base_dir: str,
                             load_bundle: Callable[[str], dict[str, Any]]) -> None:
    def available_years(bundle: dict[str, Any], region: str, indicator: str) -> list[int]:
        excluded = EXCLUDED_YEARS.get((region, indicator), set())
        return [year for year in bundle["years_by_indicator"].get(indicator, []) if year not in excluded]

    def page() -> HTMLResponse:
        with open(os.path.join(base_dir, "timeline.html"), encoding="utf-8") as file:
            return HTMLResponse(file.read(), headers={"Cache-Control": "no-cache, must-revalidate"})

    def series(region: str = "rostov", indicator: str = "population_avg", version: int | None = None) -> dict[str, Any]:
        if region not in {"rostov", "krasnodar"}:
            raise HTTPException(400, "Недоступный регион")
        bundle = overlay(load_bundle(region), indicator, version)
        meta = (bundle["metadata"].get("indicators") or {}).get(indicator)
        if not meta:
            raise HTTPException(400, "Недоступный показатель")
        territories = []
        years = available_years(bundle, region, indicator)
        coverage = {str(year): 0 for year in years}
        for oktmo, territory in bundle["territories"].items():
            original = (territory.get("indicators", {}).get(indicator) or {}).get("series") or {}
            values = {str(year): finite(original.get(str(year))) for year in years}
            for year, value in values.items():
                coverage[year] += value is not None
            territories.append({"oktmo": oktmo, "name": territory["name"],
                                "area_km2": territory.get("area_km2"), "series": values})
        result = {"region": region, "region_title": bundle["region_title"], "indicator": indicator,
                "metadata": meta, "dataset": {key: bundle["metadata"].get(key) for key in
                              ("dataset_version", "updated_at", "license", "attribution",
                               "catalog_url", "geometry_source", "legacy_oktmo_mapping",
                               "sirius_limitation", "monetary_values_note")},
                "years": years, "coverage": coverage, "total": len(territories),
                "territories": territories,
                "methodology_note": "Исторические значения показаны на современных границах МО; это не реконструкция исторических границ. Пропуски не интерполируются."}
        if meta.get("imported"):
            result["dataset"] = {"dataset_version": meta["dataset_version"], "license": meta["source"]["license"],
                                 "attribution": meta["attribution"], "catalog_url": meta["source_url"],
                                 "updated_at": meta["updated_at"], "geometry_source": bundle["metadata"].get("geometry_source")}
            result["methodology_note"] += " " + meta["methodology"]
        if (region, indicator) in EXCLUDED_YEARS:
            result["quality_note"] = "2008–2009 исключены: в исходном JSON значения населения и производной плотности Ростовской области имеют неподтверждённую единицу и скачок порядка 1000× к 2010 году."
        return result

    def catalog(region: str = "rostov", studio: bool = False, version: int | None = None) -> dict[str, Any]:
        if region not in {"rostov", "krasnodar"}:
            raise HTTPException(400, "Недоступный регион")
        bundle = overlay(load_bundle(region), version=version, metadata_only=True)
        return {"region": region, "indicators": [
            {"id": key, "name": value.get("name"), "unit": value.get("unit"),
             "version": value.get("dataset_version"), "kind": value.get("kind"), "signed": value.get("signed", False),
             "years": available_years(bundle, region, key),
             "is_nominal": bool(value.get("is_nominal"))}
            for key, value in bundle["metadata"].get("indicators", {}).items()
            if available_years(bundle, region, key) and (studio or not value.get("imported")
                or (value["comparable"] and len(value["years"]) >= 2))]}

    def changes(region: str = "rostov", indicator: str = "population_avg",
                year_a: int = 2010, year_b: int = 2024) -> dict[str, Any]:
        data = series(region, indicator)
        if not data["metadata"].get("comparable", True):
            raise HTTPException(422, "Периоды несопоставимы")
        if year_a not in data["years"] or year_b not in data["years"] or year_a >= year_b:
            raise HTTPException(400, "Выберите два доступных года по возрастанию")
        output = []
        for territory in data["territories"]:
            values = territory["series"]
            output.append({"oktmo": territory["oktmo"], "name": territory["name"],
                           "value_a": values[str(year_a)], "value_b": values[str(year_b)],
                           **change(values[str(year_a)], values[str(year_b)], indicator)})
        if data["metadata"].get("signed"):
            for item in output:
                item["relative"] = None
        rows = list(overlay(load_bundle(region), indicator, data["metadata"].get("dataset_version"))["territories"].values())
        def regional(year):
            if data["metadata"].get("aggregation") != "sum":
                return aggregate(rows, indicator, str(year))
            values = [t["series"][str(year)] for t in data["territories"]]
            coverage = sum(v is not None for v in values)
            return {"value": sum(values) if coverage == len(values) else None, "coverage": coverage, "total": len(values)}
        return {"region": region, "indicator": indicator, "year_a": year_a, "year_b": year_b,
                "unit": data["metadata"].get("unit"), "territories": output,
                "regional_a": regional(year_a),
                "regional_b": regional(year_b),
                "relative_available": not data["metadata"].get("signed") and indicator not in {"natural_growth", "migration_growth"},
                "nominal": bool(data["metadata"].get("is_nominal"))}

    def export_csv(region: str = "rostov", indicator: str = "population_avg",
                   oktmo: str | None = None, items: str | None = None, version: int | None = None) -> Response:
        data = series(region, indicator, version)
        territories = data["territories"]
        selection = [oktmo] if oktmo else [code.strip() for code in items.split(",")] if items else []
        if selection:
            if len(selection) > 5 or len(set(selection)) != len(selection) or any(not code.isdigit() or len(code) != 8 for code in selection):
                raise HTTPException(400, "Выберите до пяти уникальных ОКТМО")
            indexed = {territory["oktmo"]: territory for territory in territories}
            if any(code not in indexed for code in selection):
                raise HTTPException(404, "Муниципалитет не найден")
            territories = [indexed[code] for code in selection]
        stream = io.StringIO()
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["Регион", "ОКТМО", "Муниципалитет", "Показатель", "Год", "Значение", "Единица", "Источник", "Методика"])
        for territory in territories:
            for year in data["years"]:
                writer.writerow([_safe_csv(data["region_title"]), territory["oktmo"], _safe_csv(territory["name"]),
                                 _safe_csv(data["metadata"].get("name")), year,
                                 "" if territory["series"][str(year)] is None else territory["series"][str(year)],
                                 _safe_csv(data["metadata"].get("unit")),
                                 data["metadata"].get("source_url", ""), data["methodology_note"]])
        return Response("\ufeff" + stream.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="geoatlas-timeline.csv"',
                                 "Cache-Control": "no-store"})

    app.add_api_route("/timeline", page, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/api/timeline/catalog", catalog, methods=["GET"])
    app.add_api_route("/api/timeline/series", series, methods=["GET"])
    app.add_api_route("/api/timeline/changes", changes, methods=["GET"])
    app.add_api_route("/api/timeline/export.csv", export_csv, methods=["GET"])
