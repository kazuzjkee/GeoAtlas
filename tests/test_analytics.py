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
    }
