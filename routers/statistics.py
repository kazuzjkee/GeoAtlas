"""Administrative import and publication. Only current revisions reach map clients."""
import csv
import io
import json
from typing import Literal

from fastapi import Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import ValidationError

import geo_statistics as stats
import map_manager
from statistics_table import MAX_BYTES, parse, template
from studio_core import safe_csv_cell


def register(app, admin, user, load):
    def registry(offset: int = Query(0, ge=0, lt=2**63)):
        regions = []
        for region in stats.BUILTIN:
            b = load(region)
            regions.append(dict(id=region, title=b["region_title"], builtin=[
                dict(code=k, name=i.get("name") or k, unit=i.get("unit"), years=b["years_by_indicator"][k])
                for k, i in b["metadata"]["indicators"].items()]))
        regions.extend(dict(id=m["slug"], title=m["title"]) for m in map_manager.list_maps(published_only=True))
        with stats.connection() as conn:
            rows = conn.execute("""SELECT v.id,v.state,v.created,v.dataset,s.region,s.title,s.active,s.revision,
                t.details AS source,v.report FROM stat_versions v JOIN stat_sets s ON s.id=v.dataset
                JOIN stat_sources t ON t.version=v.id ORDER BY v.id DESC LIMIT 50 OFFSET ?""", (offset,))
            return dict(regions=regions, versions=[{**dict(r), "source": json.loads(r["source"]),
                        "report": {**stats.summary(json.loads(r["report"])), "issues": []}} for r in rows])

    def download(fmt: Literal["csv", "xlsx"], wide: bool = False):
        return Response(template(wide, fmt == "xlsx"), media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="statistics_template.{fmt}"'})

    def upload(file: UploadFile = File(...), options: str = Form("{}"), config: str = Form(""),
               draft: bool = Form(False), field: str = Form(""),
               key_col: str = Form(""), name_col: str = Form("")):
        try:
            settings = stats.Options.model_validate_json(options)
            info, rows = parse(file.file.read(MAX_BYTES + 1), file.filename or "", settings, inspect=not (config or field or key_col or name_col))
            if key_col or name_col:
                keys = dict.fromkeys(row.get(key_col) or row.get(name_col, "") for _, row in rows)
                info["keys"] = list(keys)[:1000]
            if field:
                codes = sorted({row[field] for _, row in rows})
                stats.check(len(codes) <= 32, "Не более 32 показателей")
                info["codes"] = codes
        except Exception as exc:
            detail = str(exc) if type(exc) is ValueError else "Проверьте кодировку, лист, заголовок и формат CSV/XLSX"
            raise HTTPException(422, detail) from exc
        if not config:
            return info
        try:
            cfg = stats.Config.model_validate_json(config)
            return stats.save(cfg, rows, load, draft)
        except ValidationError as exc:
            error = exc.errors()[0]
            raise HTTPException(422, f"Проверьте поле {'.'.join(map(str,error['loc']))}. {error['msg']}") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def directory(region: str):
        try:
            names, aliases, geo = stats.geography(region, load)
            return dict(names=names, aliases=aliases, geography=geo)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    def details(version: int, offset: int = Query(0, ge=0, lt=2**63), against: int | None = None,
                code: str = "", year: int | None = Query(None, ge=1000, le=9999)):
        with stats.connection() as conn:
            try:
                v = stats.version_info(conn, version)
                diff = stats.compare(conn, against, version) if against else None
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from exc
            indicators = [json.loads(r[0]) for r in conn.execute(
                "SELECT details FROM stat_indicators WHERE version=? ORDER BY rowid", (version,))]
            mappings = [dict(r) for r in conn.execute("""SELECT * FROM stat_matches WHERE version=?
                ORDER BY territory IS NOT NULL,original LIMIT 50 OFFSET ?""", (version, offset))]
            manual = dict(conn.execute("SELECT original,territory FROM stat_matches WHERE version=? AND method='вручную'", (version,)))
            values = dict(conn.execute("SELECT territory,value FROM stat_values WHERE version=? AND code=? AND year=?",
                                       (version, code, year)))
            events = [dict(r) for r in conn.execute(
                "SELECT version,previous,at FROM stat_events WHERE dataset=? ORDER BY id DESC LIMIT 50", (v["dataset"],))]
            return dict(config={**json.loads(v["config"]), "dataset": v["dataset"], "revision": v["revision"],
                                "manual": manual, "indicators": indicators, "source": json.loads(v["source"])},
                        report=stats.summary(json.loads(v["report"])), mappings=mappings, values=values,
                        events=events, diff=diff, active=v["active"], state=v["state"])

    def report(version: int):
        if not 0 < version < 2**63:
            raise HTTPException(404, "Версия не найдена")
        with stats.connection() as conn:
            row = conn.execute("SELECT report FROM stat_versions WHERE id=?", (version,)).fetchone()
            if not row:
                raise HTTPException(404, "Версия не найдена")
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow(["Строка", "Тип", "Пояснение"])
        for line in json.loads(row[0])["issues"]:
            writer.writerow([safe_csv_cell(cell) for cell in line])
        return Response("\ufeff"+out.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=validation.csv"})

    def publish(version: int, revision: int, confirm: bool = False, actor=Depends(admin)):
        try:
            return stats.publish(version, revision, load, actor.get("id"), confirm)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    prefix = "/api/admin/statistics"
    restricted = [Depends(admin)]
    app.add_api_route(prefix + "", registry, methods=["GET"], dependencies=restricted)
    app.add_api_route(prefix + "/template/{fmt}", download, methods=["GET"], dependencies=restricted)
    app.add_api_route(prefix + "/import", upload, methods=["POST"], dependencies=restricted)
    app.add_api_route(prefix + "/regions/{region}", directory, methods=["GET"], dependencies=restricted)
    app.add_api_route(prefix + "/{version}/details", details, methods=["GET"], dependencies=restricted)
    app.add_api_route(prefix + "/{version}/report.csv", report, methods=["GET"], dependencies=restricted)
    app.add_api_route(prefix + "/{version}/publish", publish, methods=["POST"], dependencies=restricted)

    @app.get("/api/user-maps/{slug}/statistics", dependencies=[Depends(user)])
    def regional_data(slug: str):
        try:
            item = map_manager.get_by_slug(slug)
        except map_manager.MapError as exc:
            raise HTTPException(404, "Карта недоступна") from exc
        catalog, series = stats.published(slug, geography_id=f'{item["current_version"]}:{item["sha256"]}')
        return {"catalog": catalog, "series": series}
