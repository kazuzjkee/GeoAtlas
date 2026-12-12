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
    def registry(offset: int = Query(0, ge=0, lt=2**63), region: str = "", category: str = "",
                 year: int | None = Query(None, ge=1000, le=9999), state: str = "",
                 q: str = Query("", max_length=120), order: Literal["id", "title", "state"] = "id"):
        groups = {
            "Население": ("population_avg", "population_density"),
            "Демография": ("births", "deaths", "natural_growth", "migration_growth"),
            "Экономика": ("investments_per_capita", "average_wage"),
            "Сельское хозяйство": ("agriculture_output",),
            "Инфраструктура": ("housing_commissioned",),
            "Социальная сфера": ("preschool_places", "preschool_pupils"),
        }
        categories = {key: title for title, keys in groups.items() for key in keys}
        regions = []
        years = set()
        query = q.strip().casefold()
        for key in stats.BUILTIN:
            b = load(key)
            meta = b["metadata"]
            attribution = meta.get("attribution", "")
            builtin = []
            for code, item in meta["indicators"].items():
                periods = b["years_by_indicator"][code]
                years.update(map(int, periods))
                metric = dict(code=code, name=item.get("name") or code, unit=item.get("unit"),
                              category=categories.get(code, "Другое"), years=periods)
                if (state in ("", "published") and (not region or key == region)
                        and (not category or category == metric["category"]) and (not year or year in periods)
                        and query in (str(metric) + attribution + b["region_title"]).casefold()):
                    builtin.append(metric)
            regions.append(dict(id=key, title=b["region_title"], builtin=builtin, attribution=attribution,
                                license=meta.get("license"), version=meta.get("dataset_version")))
        regions.extend(dict(id=m["slug"], title=m["title"]) for m in map_manager.list_maps(published_only=True))
        sorting = {"id": "v.id DESC", "title": "fold(s.title),v.id DESC", "state": "v.state,v.id DESC"}[order]
        with stats.connection() as conn:
            conn.create_function("fold", 1, str.casefold)
            conn.execute("BEGIN")
            filters = set(groups)
            filters.update(row[0] for row in conn.execute(
                "SELECT DISTINCT json_extract(details,'$.category') FROM stat_indicators"))
            years.update(row[0] for row in conn.execute("SELECT DISTINCT year FROM stat_values"))
            # Match category and year on the same indicator, before paginating versions.
            rows = conn.execute(f"""SELECT v.id,v.state,v.created,v.dataset,s.region,s.title,s.active,s.revision,
                t.details AS source,v.report,json_group_object(i.code,json_extract(i.details,'$.category')) AS groups
                FROM stat_versions v JOIN stat_sets s ON s.id=v.dataset
                JOIN stat_sources t ON t.version=v.id JOIN stat_indicators i ON i.version=v.id
                WHERE (:region='' OR s.region=:region) AND (:state='' OR v.state=:state)
                AND (:category='' OR json_extract(i.details,'$.category')=:category)
                AND (:year IS NULL OR EXISTS (SELECT 1 FROM stat_values x
                    WHERE x.version=v.id AND x.code=i.code AND x.year=:year))
                AND (:q='' OR instr(fold(s.title),:q) OR instr(fold(t.details),:q) OR instr(fold(i.details),:q))
                GROUP BY v.id ORDER BY {sorting} LIMIT 51 OFFSET :offset""",
                dict(region=region, state=state, category=category, year=year, q=query, offset=offset))
            versions = []
            more = False
            for row in rows:
                if len(versions) == 50:
                    more = True
                    break
                data = dict(row)
                matched = json.loads(data.pop("groups"))
                report = json.loads(data.pop("report"))
                report["issues"] = []
                report["stats"] = [dict(item, category=matched[item["code"]]) for item in report["stats"]
                                   if item["code"] in matched]
                versions.append({**data, "source": json.loads(data["source"]), "report": report})
            return dict(regions=regions, versions=versions, categories=sorted(filters), years=sorted(years), more=more)

    @app.get("/api/statistics/revision", dependencies=[Depends(user)])
    def revision():
        # A rollback also inserts an event, even when the active version number decreases.
        with stats.connection() as conn:
            return {"revision": conn.execute("SELECT coalesce(max(id),0) FROM stat_events").fetchone()[0]}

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
