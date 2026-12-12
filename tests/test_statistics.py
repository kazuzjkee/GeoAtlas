"""Synthetic fixtures only. No imports into working GeoAtlas databases."""
import io
import json
import sqlite3
import zipfile

import pytest
from openpyxl import Workbook

import backup_service
import db
import geo_statistics as stats
import server
from statistics_table import parse, template

BASE = "/api/admin/statistics"
LOAD = server._load_analytics_region_bundle
SOURCE = dict(name="Тест", author="QA", url="https://example.test/fixture", dataset="Synthetic",
              received="2025-01-01", period="2020–2022", terms="Тест", license="Test", limitations="Тест", rights=True)
ITEM = dict(field="balance", code="balance", name="Баланс", unit="ед.", category="Тест", kind="absolute",
            methodology="Только синтетическая проверка", comparable=True)
CSV = "code;year;balance\n60601000;2020;0\n60601000;2021;\n60601000;2022;-2,5\n"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "test.db"))
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GEOATLAS_BACKUP_DIR", str(tmp_path / "backup"))
    db.init_db()
    db.init_db()
    return tmp_path


def config(**kwargs):
    return stats.Config.model_validate(dict(dict(region="rostov", title="Тест", source=SOURCE,
        indicators=[ITEM], id_col="code", year_col="year"), **kwargs))


def save(cfg, text=CSV, draft=False):
    return stats.save(cfg, parse(text.encode(), "test.csv", stats.Options())[1], LOAD, draft)


@pytest.mark.parametrize("enc,sep", [("utf-8-sig", ";"), ("cp1251", "\t"), ("utf-8", ",")])
def test_encoding(enc, sep):
    raw = ("Отчёт\nкод;год;значение\n03501000;2024;0.5".replace(";", sep)).encode(enc)
    info, rows = parse(raw, "any.CSV", stats.Options(header=2))
    assert info["separator"] == sep and rows[0][1]["код"] == "03501000"


def test_xlsx_limits_formulas_and_templates(client):
    for wide in (True, False):
        tables = [parse(template(wide, excel), "test." + ("xlsx" if excel else "csv"), stats.Options())[1]
                  for excel in (False, True)]
        assert tables[0] == tables[1]
    book = Workbook()
    book.active.append(["id", "value"])
    book.active.append(["001", "=1+2"])
    second = book.create_sheet("Лист 2")
    second.append(["id", "value"])
    second.append(["001", 0])
    buf = io.BytesIO()
    book.save(buf)
    assert parse(buf.getvalue(), "test.xlsx", stats.Options(sheet="Лист 2"))[1][0][1]["id"] == "001"
    with pytest.raises(ValueError, match="формул"):
        parse(buf.getvalue(), "test.xlsx", stats.Options())
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("sheet.xml", b" " * (25 * 1024**2))
    for name, raw in [("bad.xlsm", buf.getvalue()), ("bad.xlsx", bomb.getvalue()), ("bad.xlsx", b"PK\x03\x04")]:
        assert client.post(BASE+"/import", files={"file": (name, raw)}).status_code == 422


def test_long_alias_and_invalid_rows(isolated):
    cfg = config(region="krasnodar", indicator_col="metric", value_col="v", unit_col="unit")
    head = "code;year;metric;v;unit\n"
    result = save(cfg, head+"03703000;2022;balance;-1;ед.\n03501000;2022;balance;0;ед.\n"
                  "03501000123;2022;balance;0;ед.\n03501000;;balance;0;ед.\n03501000;2024;balance;8;%\n")
    assert result["errors"] == 4 and result["state"] == "error"
    with db._conn() as conn:
        assert tuple(conn.execute("SELECT territory,oktmo,value,original FROM stat_values").fetchone()) == (
            "03501000", "03501000", -1, "03703000")
    with pytest.raises(ValueError):
        stats.publish(result["version"], 0, LOAD)
    with pytest.raises(ValueError):
        config(indicators=[{**ITEM, "kind": "percent", "unit": "%", "aggregation": "sum"}])


def test_published_contracts_and_permissions(isolated, client, anon_client, student_client):
    for c in (anon_client, student_client):
        for path in ("", "/1/details", "/1/report.csv"):
            assert c.get(BASE + path).status_code in (401, 403)
        assert c.post(BASE + "/import", files={"file": ("file.csv", CSV)}).status_code in (401, 403)
        assert c.post(BASE + "/1/publish?revision=0").status_code in (401, 403)
    assert client.post(BASE + "/import", headers={"Origin": "https://invalid.test"}).status_code == 403
    response = client.post(BASE+"/import", files={"file": ("file.csv", CSV)}, data={"config": config().model_dump_json()})
    assert response.status_code == 200, response.text
    result = response.json()
    key = f"stat_{result['dataset']}_balance"
    assert result["state"] == "checked" and result["stats"][0]["missing"] == 1
    assert key not in stats.published("rostov")[0]
    assert client.post(BASE+f"/{result['version']}/publish?revision=0").status_code == 200
    def get(path):
        r = student_client.get("/api/"+path)
        assert r.status_code == 200, r.text[:200]
        return r.json()
    profile = get("passports/rostov/60601000/profile")["statistics"][key]
    assert profile["series"] == {"2020": 0, "2021": None, "2022": -2.5}
    assert profile["source"]["name"] == "Тест"
    assert key in get("analytics/historical?include_geometry=false")["metadata"]["indicators"]
    for path in ("timeline/catalog", "timeline/catalog?studio=true"):
        assert key in [obj["id"] for obj in get(path)["indicators"]]
    assert get("timeline/series?indicator="+key)["years"] == [2020, 2022]
    assert not get(f"timeline/changes?indicator={key}&year_a=2020&year_b=2022")["relative_available"]
    assert key not in LOAD("rostov")["metadata"]["indicators"]


def test_archived_series_and_blocked_drafts(isolated, student_client, monkeypatch):
    a = save(config())
    stats.publish(a["version"], 0, LOAD)
    cfg = config(dataset=a["dataset"], revision=1)
    b = save(cfg, CSV.replace("-2,5", "8"))
    url = f"/api/timeline/series?indicator=stat_{a['dataset']}_balance"
    assert student_client.get(url + f"&version={b['version']}").status_code == 400
    stats.publish(b["version"], 1, LOAD, confirm=True)
    for suffix, expected in (("", 8), (f"&version={a['version']}", -2.5)):
        rows = student_client.get(url + suffix).json()["territories"]
        assert next(r for r in rows if r["oktmo"] == "60601000")["series"]["2022"] == expected
    incompatible = save(config(dataset=a["dataset"], revision=2, indicators=[{**ITEM, "unit": "км"}]))
    assert incompatible["state"] == "error"
    monkeypatch.setattr(stats, "builtin_geography", lambda _: "changed")
    assert student_client.get(url).status_code == 400
    with pytest.raises(ValueError, match="геометрия"):
        stats.publish(a["version"], 2, LOAD, confirm=True)


def test_fixed_year_normalized_name_and_studio(isolated, student_client):
    name = LOAD("rostov")["territories"]["60601000"]["name"]
    cfg = config(id_col="", name_col="name", year_col="", year=2024,
                 indicators=[ITEM, {**ITEM, "field": "other", "code": "other", "name": "Второй"}])
    result = save(cfg, f"name;balance;other\n{name.upper()};0;1\n")
    stats.publish(result["version"], 0, LOAD)
    keys = {f"stat_{result['dataset']}_{i.code}" for i in cfg.indicators}
    for studio in (True, False):
        data = student_client.get(f"/api/timeline/catalog?studio={studio}").json()
        assert keys.intersection(i["id"] for i in data["indicators"]) == (keys if studio else set())
    assert next(iter(stats.published("rostov")[1])) == "60601000"


def test_conflicts_rollback_and_backup(isolated):
    first = save(config())
    a = first["version"]
    stats.publish(a, 0, LOAD)
    cfg = config(dataset=first["dataset"], revision=1, source={**SOURCE, "name": "Другой источник"})
    b = save(cfg, CSV.replace("-2,5", "6"))["version"]
    stale = save(cfg)["version"]
    with pytest.raises(ValueError):
        stats.publish(b, 1, LOAD)
    stats.publish(b, 1, LOAD, confirm=True)
    with pytest.raises(ValueError):
        stats.publish(stale, 2, LOAD, confirm=True)
    with db._conn() as conn:
        diff = stats.compare(conn, a, b)
        assert (diff["added"], diff["removed"], diff["changed"]) == (0, 0, 1)
    stats.publish(a, 2, LOAD, confirm=True)
    backup = backup_service.create_backup(db.DB_FILE)
    assert backup_service.verify_restore(backup)
    with sqlite3.connect(backup) as source, sqlite3.connect(isolated / "restored.db") as target:
        source.backup(target)
        assert target.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert target.execute("SELECT active FROM stat_sets").fetchone()[0] == a
        assert target.execute("SELECT count(*) FROM stat_events").fetchone()[0] == 3
        assert target.execute("SELECT count(*) FROM stat_matches").fetchone()[0] == 3
        assert json.loads(target.execute("SELECT details FROM stat_sources WHERE version=?", (b,)).fetchone()[0])["name"] == "Другой источник"
        assert target.execute("SELECT value FROM stat_values WHERE year=2022 AND version=?", (a,)).fetchone()[0] == -2.5


def test_draft_units_rights_and_ranges(isolated):
    result = save(config(), draft=True)
    assert result["state"] == "draft"
    with pytest.raises(ValueError):
        stats.publish(result["version"], 0, LOAD)
    bad = save(config(title="Нельзя", source={**SOURCE, "rights": False}, indicators=[{**ITEM, "minimum": 0}]),
               CSV+"60601000;2023;NaN\n")
    assert bad["errors"] == 3
    assert save(config(title="Разметка", indicators=[{**ITEM, "name": "<b>Тест</b>"}]))["state"] == "error"


def test_registry_filters_before_pagination_and_revision(isolated, client, student_client):
    def revision():
        response = student_client.get("/api/statistics/revision")
        assert "no-store" in response.headers["cache-control"]
        return response.json()["revision"]

    assert revision() == 0
    assert [len(stats.geography(r, LOAD)[0]) for r in stats.BUILTIN] == [55, 44]
    other = {**ITEM, "code": "other", "field": "other", "category": "Экология"}
    first = save(config(indicator_col="metric", value_col="v", indicators=[ITEM, other]),
                 "code;year;metric;v\n60601000;2020;balance;1\n60601000;2021;other;2\n")
    assert revision() == 0
    stats.publish(first["version"], 0, LOAD)
    for i in range(50):
        save(config(title=f"Черновик {i}"), draft=True)
    assert revision() == 1
    page = client.get(BASE).json()
    assert len(page["versions"]) == 50 and page["more"]
    assert len(client.get(BASE, params={"offset": 50}).json()["versions"]) == 1
    params = dict(category="Экология", year=2021, region="rostov", state="published", q="тЕсТ")
    data = client.get(BASE, params=params).json()
    assert not data["more"] and len(data["versions"]) == 1
    assert [s["code"] for s in data["versions"][0]["report"]["stats"]] == ["other"]
    for key, value in (("year", 2020), ("state", "draft"), ("region", "krasnodar")):
        assert not client.get(BASE, params={**params, key: value}).json()["versions"]
    next_id = save(config(dataset=first["dataset"], revision=1))["version"]
    stats.publish(next_id, 1, LOAD, confirm=True)
    assert revision() == 2
    stats.publish(first["version"], 2, LOAD, confirm=True)
    assert revision() == 3
