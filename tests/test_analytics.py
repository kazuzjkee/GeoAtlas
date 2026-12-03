import json
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def test_historical_maps_rostov_and_krasnodar(anon_client):
    r_ros = anon_client.get("/api/analytics/historical?region=rostov")
    assert r_ros.status_code == 200
    ros = r_ros.json()
    assert len(ros["territories"]) == 55
    assert len(ros["features"]) == 55
    assert ros["years_by_indicator"]["population_avg"][0] == 2008
    assert ros["years_by_indicator"]["population_avg"][-1] == 2024
    assert ros["years_by_indicator"]["births"][0] == 2010
    assert ros["years_by_indicator"]["births"][-1] == 2023

    r_krd = anon_client.get("/api/analytics/historical?region=krasnodar")
    assert r_krd.status_code == 200
    krd = r_krd.json()
    assert len(krd["territories"]) == 44
    assert len(krd["features"]) == 44
    assert krd["years_by_indicator"]["population_avg"][0] == 2009
    assert krd["years_by_indicator"]["housing_commissioned"][0] == 2006
    assert krd["years_by_indicator"]["housing_commissioned"][-1] == 2025

    # Missing values are omitted or None, never replaced with 0; e.g. 2010-2024 investments has missing year(s)
    inv_years = ros["years_by_indicator"]["investments_per_capita"]
    assert len(inv_years) < (inv_years[-1] - inv_years[0] + 1) or any(
        v is None
        for t in list(ros["territories"].values()) + list(krd["territories"].values())
        for ind in t["indicators"].values()
        for v in ind["series"].values()
    )


def test_territory_comparison_intra_and_cross_regional(anon_client):
    # 3 territories cross-regional
    r = anon_client.get(
        "/api/analytics/compare?items=rostov:60601000,rostov:60701000,krasnodar:03701000&indicator=population_avg&year=2024"
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["territories"]) == 3
    assert body["cross_regional"] is True
    assert len(body["warnings"]) >= 2
    assert body["territories"][0]["abs_diff_vs_first"] == 0
    assert body["territories"][1]["abs_diff_vs_first"] is not None
    assert body["territories"][1]["pct_diff_vs_first"] is not None

    # Signed indicator (natural_growth) must not produce misleading % diff
    r_ng = anon_client.get(
        "/api/analytics/compare?items=rostov:60601000,rostov:60701000&indicator=natural_growth&year=2023"
    )
    assert r_ng.status_code == 200
    assert r_ng.json()["territories"][1]["pct_diff_vs_first"] is None

    # A year outside the shared observed series must not produce a fictitious comparison.
    r_miss = anon_client.get(
        "/api/analytics/compare?items=rostov:60601000,rostov:60701000&indicator=population_avg&year=1999"
    )
    assert r_miss.status_code == 400
    assert "общих годах" in r_miss.json()["detail"]


def test_compare_rejects_duplicate_unknown_indicator_and_incompatible_units(anon_client, monkeypatch):
    import copy
    import server

    base = "rostov:60601000,rostov:60701000"
    for items, indicator, year, status in (
        ("rostov:60601000,rostov:60601000", "population_avg", "2024", 400),
        (base, "unknown_indicator", "2024", 400),
        (base, "population_avg", "1900", 400),
        ("rostov:60601000,unknown:60701000", "population_avg", "2024", 400),
    ):
        response = anon_client.get("/api/analytics/compare", params={"items": items, "indicator": indicator, "year": year})
        assert response.status_code == status
        assert response.json()["detail"]

    original = server._load_analytics_region_bundle

    def changed_units(region):
        bundle = copy.deepcopy(original(region))
        bundle["metadata"]["indicators"]["population_avg"]["unit"] = "чел."
        if region == "krasnodar":
            bundle["metadata"]["indicators"]["population_avg"]["unit"] = "км²"
        return bundle

    monkeypatch.setattr(server, "_load_analytics_region_bundle", changed_units)
    response = anon_client.get("/api/analytics/compare", params={
        "items": "rostov:60601000,krasnodar:03701000", "indicator": "population_avg", "year": "2024",
    })
    assert response.status_code == 422
    assert "Единицы измерения" in response.json()["detail"]


def test_historical_comparison_csv_contains_both_years_and_real_difference(anon_client):
    import csv
    import io

    bundle = anon_client.get("/api/analytics/historical?region=rostov").json()
    response = anon_client.get("/api/analytics/export/csv", params={
        "mode": "historical", "region": "rostov", "indicator": "population_avg", "year": "2024", "year_b": "2023",
    })
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
    assert rows and {row["Год"] for row in rows} == {"2024"}
    assert {row["Базовый год"] for row in rows} == {"2023"}
    for row in rows:
        series = bundle["territories"][row["ОКТМО"]]["indicators"]["population_avg"]["series"]
        first, second = series.get("2024"), series.get("2023")
        if first is None or second is None:
            assert row["Абсолютная разница"] == row["Относительная разница, %"] == ""
        else:
            assert float(row["Абсолютная разница"]) == round(float(first) - float(second), 6)
            if float(second) > 0:
                assert float(row["Относительная разница, %"]) == round((float(first) - float(second)) / float(second) * 100, 4)

    signed = anon_client.get("/api/analytics/export/csv", params={
        "mode": "historical", "region": "rostov", "indicator": "natural_growth", "year": "2023", "year_b": "2022",
    })
    assert signed.status_code == 200
    signed_rows = list(csv.DictReader(io.StringIO(signed.content.decode("utf-8-sig")), delimiter=";"))
    assert all(row["Относительная разница, %"] == "" for row in signed_rows)


def test_land_cover_real_esa_worldcover_coverage_and_shares(anon_client):
    lc_path = BASE_DIR / "public" / "maps" / "land_cover_summary.json"
    assert lc_path.is_file()

    for rk, expected_n in (("rostov", 55), ("krasnodar", 44)):
        res = anon_client.get(f"/api/analytics/land-cover?region={rk}")
        assert res.status_code == 200
        body = res.json()
        meta = body["metadata"]
        assert meta["license"] == "CC BY 4.0"
        assert "v100" in meta["methodology_warning"] and "v200" in meta["methodology_warning"]
        terrs = body["territories"]
        assert len(terrs) == expected_n

        for ok, t in terrs.items():
            assert t["area_km2"] > 0
            for yr in ("2020", "2021"):
                yobj = t["years"][yr]
                assert yobj["valid_coverage_pct"] >= 95.0
                total_share = sum(c["share_pct"] for c in yobj["classes"].values())
                assert 99.0 <= total_share <= 101.0


def test_analytics_page_catalog_and_cleanup_integrity(anon_client):
    assert anon_client.get("/analytics").status_code == 200

    cat = anon_client.get("/api/analytics/catalog")
    assert cat.status_code == 200
    datasets = cat.json()["datasets"]
    assert len(datasets) >= 5
    assert all(d["license"] and d["source_url"] for d in datasets)

    # Verify unused regional map files were removed from public/maps
    maps_dir = BASE_DIR / "public" / "maps"
    remaining = {p.name for p in maps_dir.iterdir() if p.is_file()}
    deferred = set()
    for region in ("rostov", "krasnodar", "russia"):
        html = (maps_dir / f"{region}_quiz_map.html").read_text(encoding="utf-8")
        names = re.findall(r'"/public/maps/([^"/]+\.geojson)"', html)
        assert len(names) == 2
        for name in names:
            assert re.fullmatch(rf"{region}_(rivers|water_bodies)_[a-f0-9]{{16}}\.geojson", name)
            assert (maps_dir / f"{name}.gz").is_file()
        deferred.update(f"{name}.gz" for name in names)
    assert remaining == deferred | {
        "rostov_meta.json",
        "rostov_passports.json",
        "rostov_quiz_map.html",
        "krasnodar_meta.json",
        "krasnodar_passports.json",
        "krasnodar_quiz_map.html",
        "russia_meta.json",
        "russia_quiz_map.html",
        "land_cover_summary.json",
        "terrain_municipal_stats.json",
        "terrain_spot_heights.json",
        "worldcover_tiles.mbtiles",
        "worldcover_boundaries.json.gz",
    }


def test_geometry_matching_exact_for_all_55_and_44(anon_client):
    for rk, expected_n in (("rostov", 55), ("krasnodar", 44)):
        res = anon_client.get(f"/api/analytics/historical?region={rk}")
        assert res.status_code == 200
        body = res.json()
        assert body["geometry_issues"] == []
        feats = body["features"]
        assert len(feats) == expected_n
        assert all(f["oktmo"] and not f["geometry_error"] for f in feats)
        assert len({f["oktmo"] for f in feats}) == expected_n


def test_compare_common_years_and_base_territory(anon_client):
    r = anon_client.get(
        "/api/analytics/compare?items=rostov:60601000,krasnodar:03701000&indicator=population_avg"
    )
    assert r.status_code == 200
    body = r.json()
    assert body["common_years"]
    assert int(body["selected_year"]) == body["common_years"][-1]
    assert body["territories"][0]["is_base"] is True
    assert body["territories"][1]["is_base"] is False


def test_land_cover_nodata_and_geodata_monitor_validation(tmp_path):
    import geodata_monitor

    lc_entry = next(e for e in geodata_monitor.DATA_REGISTRY if e["id"] == "esa_worldcover_10m")
    res = geodata_monitor.evaluate_dataset(lc_entry, base_dir=BASE_DIR, check_remote=False)
    assert res["check_result"] in ("pass", "warn")
    assert res["territory_count"] == 99
    assert res["coverage_pct"] >= 95.0
    assert res["license"] == "CC BY 4.0"

    # Corrupt a copy to verify status is NOT just file-existence
    maps_dir = tmp_path / "public" / "maps"
    maps_dir.mkdir(parents=True)
    bad_lc = json.loads((BASE_DIR / "public" / "maps" / "land_cover_summary.json").read_text(encoding="utf-8"))
    del bad_lc["regions"]["krasnodar"]
    (maps_dir / "land_cover_summary.json").write_text(json.dumps(bad_lc), encoding="utf-8")

    bad_res = geodata_monitor.evaluate_dataset(lc_entry, base_dir=tmp_path, check_remote=False)
    assert bad_res["check_result"] == "fail"
    assert any("krasnodar" in err for err in bad_res["errors"])


def test_ui_shared_theme_attribution_and_no_worldcover_diff():
    html = (BASE_DIR / "analytics.html").read_text(encoding="utf-8")
    js = (BASE_DIR / "public" / "analytics.js").read_text(encoding="utf-8")
    nav_js = (BASE_DIR / "public" / "nav.js").read_text(encoding="utf-8")
    idx_html = (BASE_DIR / "index.html").read_text(encoding="utf-8")

    assert '/public/theme.js' in html
    assert '/public/nav.js' in html
    assert 'id="theme-toggle"' in nav_js or 'id="theme-toggle"' in html
    assert 'value="diff"' not in html or 'Изменение 2021 vs 2020' not in html
    assert 'changes_2020_2021' not in js
    assert 'attributionControl: false' not in js
    assert 'attributionControl: true' in js
    assert 'attributionControl: false' not in idx_html


def test_russian_indicator_names_and_nominal_warnings(anon_client):
    js = (BASE_DIR / "public" / "analytics.js").read_text(encoding="utf-8")
    assert "meta.name" in js and "formatIndicatorName" in js

    for rk in ("rostov", "krasnodar"):
        r = anon_client.get(f"/api/analytics/historical?region={rk}")
        assert r.status_code == 200
        inds = r.json()["metadata"]["indicators"]
        for k, meta in inds.items():
            assert meta.get("name"), f"{rk}:{k} missing Russian name"
            assert meta.get("unit"), f"{rk}:{k} missing unit"

    cmp_res = anon_client.get(
        "/api/analytics/compare?items=rostov:60601000,krasnodar:03701000&indicator=investments_per_capita"
    )
    assert cmp_res.status_code == 200
    body = cmp_res.json()
    assert body["indicator_label"] != "investments_per_capita"
    assert body["is_nominal"] is True
    assert any("номинальных ценах" in w for w in body["warnings"])


def test_simplified_analytics_tabs_no_mode_b_and_no_estimated_layers():
    an_html = (BASE_DIR / "analytics.html").read_text(encoding="utf-8")
    assert "tab-btn-catalog" not in an_html
    assert "tab-catalog" not in an_html
    assert "lc-mode-b-btn" not in an_html
    assert "lc-mode-spatial" not in an_html

    main_py = (BASE_DIR / "main.py").read_text(encoding="utf-8")
    assert "KNOWN_POPULATION" not in main_py
    assert "KNOWN_ECONOMY" not in main_py
    assert "_estimate_metrics" not in main_py
    assert "add_choropleth_layer" not in main_py
    assert "add_economy_layer" not in main_py

    quiz_js = (BASE_DIR / "quiz.js").read_text(encoding="utf-8")
    assert "btn-chart-pop" not in quiz_js
    assert "btn-chart-grp" not in quiz_js
    assert "Исследовать показатели территории" in quiz_js


def test_worldcover_mbtiles_metadata():
    import sqlite3

    mbt_path = BASE_DIR / "public" / "maps" / "worldcover_tiles.mbtiles"
    assert mbt_path.is_file(), "worldcover_tiles.mbtiles must be generated"
    conn = sqlite3.connect(f"file:{mbt_path}?mode=ro", uri=True)
    try:
        meta = dict(conn.execute("SELECT name, value FROM metadata").fetchall())
        assert meta["license"] == "CC BY 4.0"
        classes = json.loads(meta["classes"])
        assert [c["code"] for c in classes] == [10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100]
        cnt_2020 = conn.execute("SELECT COUNT(*) FROM tiles WHERE year='2020'").fetchone()[0]
        cnt_2021 = conn.execute("SELECT COUNT(*) FROM tiles WHERE year='2021'").fetchone()[0]
        assert cnt_2020 > 100 and cnt_2021 > 100
    finally:
        conn.close()


def test_analytics_csv_utf8_bom_and_png_export_support(anon_client):
    for url in (
        "/api/analytics/export/csv?mode=historical&region=rostov&indicator=population_avg&year=2024",
        "/api/analytics/export/csv?mode=land_cover&region=krasnodar&year=2021&class_id=40",
        "/api/analytics/export/csv?mode=compare&items=rostov:60601000,krasnodar:03701000&indicator=population_avg&year=2024",
    ):
        r = anon_client.get(url)
        assert r.status_code == 200
        assert r.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel
        text = r.content.decode("utf-8-sig")
        assert "ОКТМО" in text
        assert "Источник" in text

    an_html = (BASE_DIR / "analytics.html").read_text(encoding="utf-8")
    an_js = (BASE_DIR / "public" / "analytics.js").read_text(encoding="utf-8")
    assert "lc-mode-sat-btn" in an_html
    assert "exportAnalyticsMapPng" in an_js
    assert "exportAnalyticsCsv" in an_js
