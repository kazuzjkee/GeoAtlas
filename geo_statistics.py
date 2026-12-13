"""Versioned statistical overlays for existing GeoAtlas territory bundles."""
import hashlib
import json
import math
import re
import shutil
import time
from contextlib import closing, contextmanager
from collections import OrderedDict, defaultdict
from datetime import date
from functools import lru_cache
from pathlib import Path
import threading
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, model_validator

import db
import map_manager
from statistics_table import check, MAX_OBS

BUILTIN = ("rostov", "krasnodar")
_PUBLISHED_CACHE_LOCK = threading.Lock()
_PUBLISHED_CACHE: "OrderedDict[tuple, tuple[dict, dict]]" = OrderedDict()
_PUBLISHED_CACHE_MAX = 128


def clear_published_cache() -> None:
    """Invalidate cached published statistical overlays."""
    with _PUBLISHED_CACHE_LOCK:
        _PUBLISHED_CACHE.clear()


def _cache_put(cache_key: tuple, result: tuple[dict, dict]) -> tuple[dict, dict]:
    with _PUBLISHED_CACHE_LOCK:
        _PUBLISHED_CACHE[cache_key] = result
        _PUBLISHED_CACHE.move_to_end(cache_key)
        if len(_PUBLISHED_CACHE) > _PUBLISHED_CACHE_MAX:
            _PUBLISHED_CACHE.popitem(last=False)
    return result


@contextmanager
def connection():
    with closing(db._conn()) as conn, conn:
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn


def migrate(conn):
    sql = """
    CREATE TABLE IF NOT EXISTS stat_sets(
        id INTEGER PRIMARY KEY, region TEXT NOT NULL, title TEXT NOT NULL, active INTEGER,
        revision INTEGER NOT NULL DEFAULT 0, UNIQUE(region,title));
    CREATE TABLE IF NOT EXISTS stat_versions(
        id INTEGER PRIMARY KEY, dataset INTEGER NOT NULL REFERENCES stat_sets, base INTEGER NOT NULL,
        geography TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('draft','checked','published','archived','error')),
        created INTEGER NOT NULL, config TEXT NOT NULL, report TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS stat_history ON stat_versions(dataset,id);
    CREATE TABLE IF NOT EXISTS stat_sources(version INTEGER PRIMARY KEY REFERENCES stat_versions, details TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS stat_indicators(
        version INTEGER REFERENCES stat_versions, code TEXT, details TEXT NOT NULL, PRIMARY KEY(version,code));
    CREATE TABLE IF NOT EXISTS stat_matches(
        version INTEGER REFERENCES stat_versions, original TEXT, territory TEXT, method TEXT, PRIMARY KEY(version,original));
    CREATE TABLE IF NOT EXISTS stat_values(
        version INTEGER, region TEXT NOT NULL, territory TEXT NOT NULL, oktmo TEXT,
        code TEXT, year INTEGER, value REAL, quality TEXT NOT NULL, original TEXT NOT NULL, line INTEGER,
        PRIMARY KEY(version,code,territory,year),
        FOREIGN KEY(version,code) REFERENCES stat_indicators(version,code));
    CREATE INDEX IF NOT EXISTS stat_series ON stat_values(region,code,year,territory);
    CREATE INDEX IF NOT EXISTS stat_local ON stat_values(region,territory,version);
    CREATE TABLE IF NOT EXISTS stat_events(
        id INTEGER PRIMARY KEY, dataset INTEGER, version INTEGER, previous INTEGER, actor INTEGER, at INTEGER);
    """
    for statement in sql.split(";"):
        if statement.strip():
            conn.execute(statement)


class Model(BaseModel):
    model_config = {"str_strip_whitespace": True, "str_max_length": 600, "extra": "forbid", "allow_inf_nan": False}


class Options(Model):
    header: int = Field(default=1, ge=1, le=10)
    encoding: Literal["", "utf-8-sig", "cp1251"] = ""
    separator: Literal["", ",", ";", "\t"] = ""
    sheet: str = ""
    # Tabs are meaningful delimiters.
    model_config = {"str_strip_whitespace": False}


class Source(Model):
    name: str = Field(max_length=100)
    author: str = Field(max_length=100)
    url: str = Field(max_length=250)
    dataset: str
    received: date
    period: str
    version: str = ""
    terms: str
    license: str
    limitations: str
    rights: bool = Field(strict=True)


class Indicator(Model):
    field: str
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    name: str = Field(max_length=80)
    short: str = ""
    description: str = ""
    category: str
    unit: str = Field(max_length=60)
    kind: Literal["absolute", "relative", "percent", "specific"]
    precision: int = Field(default=2, ge=0, le=8)
    minimum: float | None = None
    maximum: float | None = None
    methodology: str
    aggregation: Literal["none", "sum"] = "none"
    comparable: bool = False
    signed: bool = False

    @model_validator(mode="after")
    def valid(self):
        check(all((self.name, self.field, self.category, self.unit, self.methodology)), "Заполните описание показателя и единицу")
        check(self.kind == "absolute" or self.aggregation == "none", "Сумма допустима только для абсолютных величин")
        check((self.kind == "percent") == (self.unit == "%"), "Проверьте тип показателя и единицу %")
        check(self.minimum is None or self.maximum is None or self.minimum <= self.maximum, "Минимум больше максимума")
        return self


class Config(Model):
    region: str
    title: str = Field(min_length=1, max_length=65)
    dataset: int | None = Field(default=None, gt=0, lt=2**63)
    revision: int = 0
    id_col: str = ""
    name_col: str = ""
    year_col: str = ""
    year: int | None = None
    indicator_col: str = ""
    value_col: str = ""
    unit_col: str = ""
    indicators: list[Indicator] = Field(min_length=1, max_length=32)
    source: Source
    manual: dict[str, str] = Field(default_factory=dict, max_length=1000)


@lru_cache(maxsize=8)
def _digest(path, mtime_ns, size):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def builtin_geography(region):
    path = Path(__file__).parent / "public" / "maps" / f"{region}_meta.json"
    info = path.stat()
    return _digest(path, info.st_mtime_ns, info.st_size)


def geography(region, load):
    if region in BUILTIN:
        bundle = load(region)
        names = {k: v["name"] for k, v in bundle["territories"].items()}
        meta = bundle["metadata"]
        return names, meta.get("legacy_oktmo_mapping", {}), builtin_geography(region)
    try:
        item = map_manager.get_by_slug(region)
        path, _ = map_manager.geometry_path(item["id"], item["current_version"])
    except map_manager.MapError as exc:
        raise ValueError("Регион не опубликован") from exc
    props = [f["properties"] for f in json.loads(path.read_bytes())["features"]]
    return {p["id"]: p["name"] for p in props}, {}, f'{item["current_version"]}:{item["sha256"]}'


def normalize(value):
    return " ".join(re.findall(r"\w+", value.casefold().replace("ё", "е")))


def validate(cfg, rows, load):
    names, aliases, geo = geography(cfg.region, load)
    by_name = defaultdict(list)
    for code, name in names.items():
        by_name[normalize(name)].append(code)
    defs = {i.field: i for i in cfg.indicators}
    check(len(defs) == len(cfg.indicators) == len({i.code for i in cfg.indicators}), "Повтор столбца или кода показателя")
    check(cfg.id_col or cfg.name_col, "Укажите идентификатор или название территории")
    check(bool(cfg.indicator_col) == bool(cfg.value_col), "Нужны столбцы показателя и значения")
    columns = {cfg.id_col, cfg.name_col, cfg.year_col, cfg.indicator_col, cfg.value_col, cfg.unit_col} - {""}
    if not cfg.indicator_col:
        columns.update(defs)
    check(columns <= rows[0][1].keys(), "Столбцы файла изменились")
    check(len(rows)*(1 if cfg.indicator_col else len(defs)) <= MAX_OBS, "Не более 100 000 наблюдений")
    issues, matches, values, seen = [], {}, [], set()
    errors = warnings = 0

    def issue(line, message, warning=False):
        nonlocal errors, warnings
        errors += not warning
        warnings += warning
        if len(issues) < 5000:
            issues.append([line, "Предупреждение" if warning else "Ошибка", message])

    src = cfg.source.model_dump(mode="json")
    if not all(v for k, v in src.items() if k != "version"):
        issue(0, "Заполните источник и подтвердите права использования")
    url = urlsplit(src["url"])
    if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
        issue(0, "Нужна ссылка HTTP(S) без учётных данных")
    if not any(re.search("[А-Яа-яЁё]", i.name) for i in defs.values()):
        issue(0, "Укажите русскоязычное название показателя", True)
    if re.search(r'[<>\x00-\x1f]', json.dumps([src, [i.model_dump() for i in defs.values()], cfg.title], ensure_ascii=False)):
        issue(0, "HTML в метаданных запрещён")
    for line, row in rows:
        key = row.get(cfg.id_col, "")
        name = row.get(cfg.name_col, "")
        original = key or name
        target, method = None, "нет соответствия"
        if key in names:
            target, method = key, "ОКТМО" if cfg.region in BUILTIN else "ID"
        elif key in aliases and aliases[key] in names:
            target, method = aliases[key], "исторический ОКТМО"
        elif original and cfg.manual.get(original) in names:
            target, method = cfg.manual[original], "вручную"
        elif name:
            candidates = by_name[normalize(name)]
            if len(candidates) == 1 and not key:
                target, method = candidates[0], "название"
            elif candidates:
                method = "неоднозначно" if len(candidates) > 1 else "проверьте код"
        matches[original] = (target, method)
        if not target:
            issue(line, f"Территория {original[:120]} — {method}")
            continue
        if method in ("исторический ОКТМО", "вручную"):
            issue(line, f"{original} → {target} ({method}). Проверьте современные границы.", True)
        if name and normalize(name) != normalize(names[target]):
            issue(line, "Название отличается от справочника", True)
        year = row.get(cfg.year_col, str(cfg.year or ""))
        if not re.fullmatch(r"[1-9][0-9]{3}", year):
            issue(line, "Нужен четырёхзначный год")
            continue
        fields = [row[cfg.indicator_col]] if cfg.indicator_col else defs
        for field in fields:
            item = defs.get(field)
            if not item:
                issue(line, "Не настроен показатель " + field[:80])
                continue
            identity = (target, item.code, int(year))
            if identity in seen:
                issue(line, f"Дубликат {target}, {item.code}, {year}")
                continue
            seen.add(identity)
            if cfg.unit_col and row[cfg.unit_col] != item.unit:
                issue(line, f"{item.code} — неверная единица")
                continue
            raw = row[cfg.value_col or field]
            if raw.lower() in ("", "null", "na", "н/д", "—", ".."):
                value = None
                issue(line, item.code + " — пропуск", True)
            else:
                if not re.fullmatch(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?", raw):
                    issue(line, item.code + " — неверное число")
                    continue
                value = float(raw.replace(",", "."))
                if not math.isfinite(value) or (item.minimum is not None and value < item.minimum) or (
                        item.maximum is not None and value > item.maximum):
                    issue(line, item.code + " — вне диапазона")
                    continue
            values.append((*identity, value, original, line))
    stats = []
    for item in defs.values():
        subset = [v for v in values if v[1] == item.code]
        numbers = [v[3] for v in subset if v[3] is not None]
        if not numbers:
            issue(0, item.code + " — нет числовых наблюдений")
        coverage = defaultdict(int)
        for _, _, yr, val, *_ in subset:
            coverage[yr] += val is not None
        if any(c < len(names) for c in coverage.values()):
            issue(0, item.code + " — неполное покрытие", True)
        stats.append(dict(code=item.code, name=item.name, unit=item.unit, coverage=coverage,
                          missing=len(subset)-len(numbers), minimum=min(numbers, default=None),
                          maximum=max(numbers, default=None), signed=item.signed or any(v < 0 for v in numbers)))
    report = dict(rows=len(rows), observations=len(values), territories=len({v[0] for v in values}),
                  total=len(names), stats=stats, errors=errors, warnings=warnings, issues=issues)
    return geo, matches, values, report


def save(cfg, rows, load, draft=False):
    geo, matches, values, report = validate(cfg, rows, load)
    check(shutil.disk_usage(Path(db.DB_FILE).parent).free > 128*1024**2, "Недостаточно места для импорта")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        dataset = cfg.dataset
        if not dataset:
            check(not conn.execute("SELECT 1 FROM stat_sets WHERE region=? AND title=?",
                                   (cfg.region, cfg.title)).fetchone(), "Набор существует. Выберите обновление.")
            dataset = conn.execute("INSERT INTO stat_sets(region,title) VALUES(?,?)", (cfg.region, cfg.title)).lastrowid
        entry = conn.execute("SELECT * FROM stat_sets WHERE id=?", (dataset,)).fetchone()
        check(entry and entry["region"] == cfg.region and entry["revision"] == cfg.revision
              and entry["title"] == cfg.title, "Набор изменился. Обновите реестр.")
        if entry["active"]:
            previous = {k: json.loads(v) for k, v in conn.execute(
                "SELECT code,details FROM stat_indicators WHERE version=?", (entry["active"],))}
            for item in cfg.indicators:
                old = previous.get(item.code)
                if old and (old["unit"] != item.unit or old["kind"] != item.kind):
                    report["errors"] += 1
                    report["issues"].insert(0, [0, "Ошибка", f"{item.code} — изменились единица или тип. Задайте новый код."])
        state = "draft" if draft else "error" if report["errors"] else "checked"
        version = conn.execute("""INSERT INTO stat_versions(dataset,base,geography,state,created,config,report)
            VALUES(?,?,?,?,?,?,?)""", (dataset, cfg.revision, geo, state, int(time.time()),
            cfg.model_dump_json(exclude={"source", "indicators", "manual"}), json.dumps(report, ensure_ascii=False))).lastrowid
        conn.execute("INSERT INTO stat_sources VALUES(?,?)", (version, cfg.source.model_dump_json()))
        conn.executemany("INSERT INTO stat_indicators VALUES(?,?,?)",
                         [(version, i.code, i.model_dump_json()) for i in cfg.indicators])
        conn.executemany("INSERT INTO stat_matches VALUES(?,?,?,?)",
                         ((version, original, *pair) for original, pair in matches.items()))
        conn.executemany("INSERT INTO stat_values VALUES(?,?,?,?,?,?,?,?,?,?)",
                         ((version, cfg.region, target, target if cfg.region in BUILTIN else None,
                           code, year, value, "missing" if value is None else "ok", original, line)
                          for target, code, year, value, original, line in values))
    return dict(dataset=dataset, version=version, state=state, **summary(report))


def summary(report):
    return {**report, "issues": report["issues"][:30]}


def version_info(conn, version):
    check(0 < version < 2**63, "Версия не найдена")
    row = conn.execute("""SELECT v.*,s.region,s.title,s.active,s.revision,t.details AS source FROM stat_versions v
        JOIN stat_sets s ON s.id=v.dataset JOIN stat_sources t ON t.version=v.id WHERE v.id=?""", (version,)).fetchone()
    check(row, "Версия не найдена")
    return dict(row)


def publish(version, expected, load, actor=None, confirm=False):
    with connection() as conn:
        v = version_info(conn, version)
    _, _, geo = geography(v["region"], load)
    check(geo == v["geography"], "Изменилась геометрия. Повторите проверку.")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        v = version_info(conn, version)
        check(v["state"] in ("checked", "archived") and v["revision"] == expected
              and (v["state"] == "archived" or v["base"] == expected), "Конфликт версий. Проверьте набор заново.")
        if v["region"] not in BUILTIN:
            item = conn.execute("SELECT current_version FROM user_maps WHERE slug=? AND status='published'",
                                (v["region"],)).fetchone()
            check(item and str(item[0]) == geo.split(":")[0], "Изменилась карта")
        check(not v["active"] or confirm, "Подтвердите замену версии после сравнения источников")
        if v["active"]:
            conn.execute("UPDATE stat_versions SET state='archived' WHERE id=?", (v["active"],))
        conn.execute("UPDATE stat_versions SET state='published' WHERE id=?", (version,))
        conn.execute("UPDATE stat_sets SET active=?,revision=revision+1 WHERE id=?", (version, v["dataset"]))
        conn.execute("INSERT INTO stat_events(dataset,version,previous,actor,at) VALUES(?,?,?,?,?)",
                     (v["dataset"], version, v["active"], actor, int(time.time())))
    clear_published_cache()
    return {"published": version}


def compare(conn, a, b):
    left, right = version_info(conn, a), version_info(conn, b)
    check(left["dataset"] == right["dataset"], "Выберите версии одного набора")
    def index(version):
        return {(r[0], r[1], r[2]): r[3] for r in conn.execute(
            "SELECT territory,code,year,value FROM stat_values WHERE version=?", (version,))}
    x, y = index(a), index(b)
    return dict(added=len(y.keys()-x.keys()), removed=len(x.keys()-y.keys()),
                changed=sum(x[k] != y[k] for k in x.keys() & y.keys()),
                versions=[dict(source=json.loads(v["source"]), stats=json.loads(v["report"])["stats"],
                               geography=v["geography"]) for v in (left, right)])


def published(region, territory=None, indicator=None, geography_id=None, version=None, metadata_only=False):
    """Read immutable active revisions in one snapshot. Never mutate the cached base."""
    if version is not None and not 0 < version < 2**63:
        return {}, {}
    if region in BUILTIN:
        geography_id = builtin_geography(region)
    with connection() as conn:
        rev = int(conn.execute("SELECT coalesce(max(id),0) FROM stat_events").fetchone()[0] or 0)
        cache_key = (db.DB_FILE, rev, region, territory, indicator, geography_id, version, bool(metadata_only))
        with _PUBLISHED_CACHE_LOCK:
            cached = _PUBLISHED_CACHE.get(cache_key)
            if cached is not None:
                _PUBLISHED_CACHE.move_to_end(cache_key)
                return cached
        conn.execute("BEGIN")
        versions = conn.execute("""SELECT s.id,s.title,v.id AS active,v.created,t.details AS source,
            i.code,i.details FROM stat_sets s JOIN stat_versions v ON v.dataset=s.id
            JOIN stat_sources t ON t.version=v.id JOIN stat_indicators i ON i.version=v.id
            WHERE s.region=? AND v.state IN ('published','archived') AND v.id=coalesce(?,s.active)
              AND (? IS NULL OR v.geography=?)""",
            (region, version, geography_id, geography_id)).fetchall()
        if not versions:
            return _cache_put(cache_key, ({}, {}))
        catalog, series = {}, defaultdict(dict)
        reports = {}
        for active, report in conn.execute("""SELECT v.id,v.report FROM stat_versions v JOIN stat_sets s ON v.dataset=s.id
                WHERE s.region=? AND v.id=coalesce(?,s.active) AND v.state IN ('published','archived')""", (region, version)):
            reports[active] = {s["code"]: s for s in json.loads(report)["stats"]}
        for row in versions:
            key = f"stat_{row['id']}_{row['code']}"
            if indicator and indicator != key:
                continue
            item, source = json.loads(row["details"]), json.loads(row["source"])
            stat = reports[row["active"]][row["code"]]
            catalog[key] = {**item, "signed": stat["signed"], "imported": True, "source": source,
                            "name": item["name"] + " · " + row["title"], "source_url": source["url"],
                            "attribution": source["name"] + " / " + source["author"],
                            "dataset_version": row["active"], "updated_at": row["created"],
                            "years": sorted(int(y) for y, count in stat["coverage"].items() if count)}
        if not catalog or metadata_only:
            return _cache_put(cache_key, (catalog, {}))
        args = [version, region]
        query = """SELECT s.id,x.territory,x.code,x.year,x.value FROM stat_sets s
                   JOIN stat_values x ON x.version=coalesce(?,s.active) AND x.region=s.region WHERE s.region=?"""
        if version is not None:
            query += " AND s.id=(SELECT dataset FROM stat_versions WHERE id=?)"
            args.append(version)
        if territory:
            query += " AND x.territory=?"
            args.append(territory)
        if indicator:
            query += " AND x.code=? AND s.id=?"
            args.extend([catalog[indicator]["code"], indicator.split("_")[1]])
        for dataset, target, code, year, value in conn.execute(query, args):
            key = f"stat_{dataset}_{code}"
            if key in catalog:
                series[target].setdefault(key, {"series": {}})["series"][str(year)] = value
        return _cache_put(cache_key, (catalog, dict(series)))


def overlay(bundle, indicator=None, version=None, metadata_only=False):
    if indicator and not indicator.startswith("stat_"):
        return bundle
    catalog, series = published(bundle["region"], indicator=indicator, version=version, metadata_only=metadata_only)
    if not catalog:
        return bundle
    meta = bundle["metadata"]
    return {**bundle, "metadata": {**meta, "indicators": {**meta["indicators"], **catalog}},
            "years_by_indicator": {**bundle["years_by_indicator"], **{k: v["years"] for k, v in catalog.items()}},
            "territories": {k: {**v, "indicators": {**v["indicators"], **series.get(k, {})}}
                            for k, v in bundle["territories"].items()}}
