import json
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

    # Missing year handled cleanly with None
    r_miss = anon_client.get(
        "/api/analytics/compare?items=rostov:60601000,rostov:60701000&indicator=population_avg&year=1999"
    )
    assert r_miss.status_code == 200
    assert r_miss.json()["territories"][0]["selected_year_value"] is None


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
    assert remaining == {
        "rostov_meta.json",
        "rostov_passports.json",
        "rostov_quiz_map.html",
        "krasnodar_meta.json",
        "krasnodar_passports.json",
        "krasnodar_quiz_map.html",
        "russia_meta.json",
        "russia_quiz_map.html",
        "land_cover_summary.json",
        "worldcover_tiles.mbtiles",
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
    idx_html = (BASE_DIR / "index.html").read_text(encoding="utf-8")

    assert '/public/theme.js' in html
    assert 'id="theme-toggle"' in html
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


def test_worldcover_mbtiles_and_raster_endpoints(anon_client):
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
        sample_z, sample_x, sample_y = conn.execute(
            "SELECT zoom_level, tile_column, tile_row FROM tiles WHERE year='2021' AND zoom_level=8 LIMIT 1"
        ).fetchone()
    finally:
        conn.close()

    # Tile endpoint: all classes & single-class filter
    r_all = anon_client.get(f"/api/analytics/land-cover/tiles/2021/{sample_z}/{sample_x}/{sample_y}.png")
    assert r_all.status_code == 200
    assert r_all.headers["content-type"].startswith("image/png")
    assert r_all.content.startswith(b"\x89PNG")

    r_cls = anon_client.get(f"/api/analytics/land-cover/tiles/2021/{sample_z}/{sample_x}/{sample_y}.png?class_id=40")
    assert r_cls.status_code == 200
    assert r_cls.content.startswith(b"\x89PNG")

    # Point inspection endpoint inside Rostov Oblast (Azov district ~ 47.0, 39.4)
    r_pt = anon_client.get("/api/analytics/land-cover/point?year=2021&lat=47.0&lon=39.4")
    assert r_pt.status_code == 200
    pt = r_pt.json()
    assert pt["has_data"] is True
    assert pt["class_id"] in {10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100}
    assert pt["version"] == "v200"
    assert pt["resolution"] == "10 м"
    assert "ESA WorldCover" in pt["source"]

    # Point outside region returns has_data=False cleanly
    r_out = anon_client.get("/api/analytics/land-cover/point?year=2020&lat=55.75&lon=37.61")
    assert r_out.status_code == 200
    assert r_out.json()["has_data"] is False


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
