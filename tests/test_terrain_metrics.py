"""Targeted unit tests for morphometric algorithms (slope, aspect, TRI, local relief, TPI)
and zonal/summary invariants using small synthetic rasters."""
from __future__ import annotations

import math
import numpy as np
import pytest

import terrain_metrics


def test_flat_surface_and_negative_elevations():
    dem = np.full((7, 7), -28.5, dtype=np.float32)
    res = terrain_metrics.compute_morphometry(dem, dx_m=30.0, dy_m=30.0)
    # Edges (1 px for 3x3, 2 px for 5x5) must be NaN
    assert np.isnan(res["slope"][0, 3])
    assert np.isnan(res["relief"][1, 3])
    # Center 3x3 is valid and flat
    assert res["slope"][3, 3] == pytest.approx(0.0, abs=1e-5)
    assert res["aspect"][3, 3] == -1.0  # flat below 1.0 deg threshold
    assert res["tri"][3, 3] == pytest.approx(0.0, abs=1e-5)
    assert res["relief"][3, 3] == pytest.approx(0.0, abs=1e-5)
    assert res["tpi"][3, 3] == pytest.approx(0.0, abs=1e-5)


def test_known_slope_and_cardinal_aspects():
    # Slope = 45 degrees (dz/dx = -1 -> faces East 90 deg)
    rows, cols = 7, 7
    x = np.arange(cols, dtype=np.float64) * 30.0
    dem_east = np.tile(-x, (rows, 1))
    res_east = terrain_metrics.compute_morphometry(dem_east, dx_m=30.0, dy_m=30.0)
    assert res_east["slope"][3, 3] == pytest.approx(45.0, abs=1e-3)
    assert res_east["aspect"][3, 3] == pytest.approx(90.0, abs=1e-3)
    assert terrain_metrics.classify_aspect(float(res_east["aspect"][3, 3])) == "E"

    # Faces North (0 deg): elevation increases southward (along row index)
    y = np.arange(rows, dtype=np.float64) * 30.0
    dem_north = np.tile(y[:, None] * math.tan(math.radians(15.0)), (1, cols))
    res_north = terrain_metrics.compute_morphometry(dem_north, dx_m=30.0, dy_m=30.0)
    assert res_north["slope"][3, 3] == pytest.approx(15.0, abs=1e-3)
    assert res_north["aspect"][3, 3] == pytest.approx(0.0, abs=1e-3)
    assert terrain_metrics.classify_aspect(float(res_north["aspect"][3, 3])) == "N"

    # Faces South (180 deg) and West (270 deg)
    res_south = terrain_metrics.compute_morphometry(-dem_north, dx_m=30.0, dy_m=30.0)
    assert res_south["aspect"][3, 3] == pytest.approx(180.0, abs=1e-3)
    res_west = terrain_metrics.compute_morphometry(-dem_east, dx_m=30.0, dy_m=30.0)
    assert res_west["aspect"][3, 3] == pytest.approx(270.0, abs=1e-3)


def test_nodata_and_local_relief_tri_separation():
    dem = np.zeros((9, 9), dtype=np.float32)
    dem[4, 4] = 10.0
    dem[2, 2] = np.nan  # NoData inside 5x5 of (4,4) and 3x3 of (3,3)

    res = terrain_metrics.compute_morphometry(dem, dx_m=30.0, dy_m=30.0)
    # (3,3) has (2,2)=NaN in its 3x3 neighborhood -> must be NaN
    assert np.isnan(res["slope"][3, 3])
    assert np.isnan(res["tri"][3, 3])
    # (4,4) has valid 3x3, so TRI = sqrt(8 * 10^2) = sqrt(800)
    assert res["tri"][4, 4] == pytest.approx(math.sqrt(800.0), abs=1e-3)
    # (4,4) has (2,2)=NaN in its 5x5 window -> local relief must be NaN
    assert np.isnan(res["relief"][4, 4])
    # (5,5) has valid 5x5 window containing (4,4)=10 and 0 -> local relief = 10.0
    assert res["relief"][5, 5] == pytest.approx(10.0, abs=1e-3)


def test_deterministic_summary_rules():
    stats = {
        "elev_min_m": -5.0,
        "elev_max_m": 180.0,
        "elev_range_m": 185.0,
        "elev_mean_m": 65.0,
        "slope_mean_deg": 1.8,
        "slope_bins_pct": {"0_5": 92.0, "5_15": 7.0, "15_25": 1.0, "25_35": 0.0, "35_plus": 0.0},
        "aspect_bins_pct": {"flat": 55.0, "N": 10.0, "S": 35.0},
        "tri_mean_m": 2.4,
    }
    reg = {"elev_mean_m": 90.0, "slope_mean_deg": 2.5}
    lines = terrain_metrics.build_deterministic_summary("Тестовый район", stats, reg)
    joined = " ".join(lines)
    assert "-5.0 м" in joined and "180.0 м" in joined
    assert "равнинный" in joined.lower()
    assert "плоские поверхности" in joined.lower()
    assert "ниже среднего уровня" in joined.lower()


def test_real_99_municipalities_zonal_stats_and_shares():
    import json
    from pathlib import Path

    stats_path = Path(__file__).resolve().parents[1] / "public" / "maps" / "terrain_municipal_stats.json"
    data = json.loads(stats_path.read_text(encoding="utf-8"))

    for region, expected_count in (("rostov", 55), ("krasnodar", 44)):
        reg_block = data["regions"][region]
        munis = reg_block["municipalities"]
        assert len(munis) == expected_count
        for oktmo, m in munis.items():
            assert len(oktmo) == 8 and oktmo.isdigit()
            assert m["dem_coverage_pct"] == 100.0
            assert m["elev_min_m"] <= m["elev_median_m"] <= m["elev_max_m"]
            assert abs(sum(m["slope_bins_pct"].values()) - 100.0) <= 0.25
            assert abs(sum(m["aspect_bins_pct"].values()) - 100.0) <= 0.25
            assert abs(sum(m["elevation_bins_pct"].values()) - 100.0) <= 0.25
            assert len(m["hypsometric_curve"]) == 11

    # Mountainous Krasnodar Krai must have higher max elevation & mean slope than Rostov Oblast
    r_sum = data["regions"]["rostov"]["region_summary"]
    k_sum = data["regions"]["krasnodar"]["region_summary"]
    assert k_sum["elev_max_m"] > 3000.0
    assert k_sum["slope_mean_deg"] > r_sum["slope_mean_deg"]


def test_morphometry_api_endpoints_and_missing_layer_graceful_503(anon_client, tmp_path, monkeypatch):
    import sqlite3
    import io
    from PIL import Image

    # Passport profile includes terrain_morphometry & deterministic summary
    prof = anon_client.get("/api/passports/rostov/60601000/profile")
    assert prof.status_code == 200
    pb = prof.json()
    assert pb["terrain_morphometry"]["oktmo"] == "60601000"
    assert len(pb["terrain_summary"]) >= 3

    # Municipality morphometry endpoint validates region and OKTMO
    m_ok = anon_client.get("/api/terrain/krasnodar/municipalities/03701000")
    assert m_ok.status_code == 200
    assert m_ok.json()["municipality"]["oktmo"] == "03701000"
    assert anon_client.get("/api/terrain/rostov/municipalities/bad").status_code == 400

    # Isolated empty terrain dir -> derived layer returns clean 503
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(tmp_path / "empty_data"))
    monkeypatch.setenv("GEOATLAS_TERRAIN_DIR", str(tmp_path / "empty_builtin"))
    assert anon_client.get("/api/terrain/rostov/layers/slope/6/39/22.png").status_code == 503

    # With slope MBTiles present, endpoint returns valid RGBA PNG
    tdir = tmp_path / "empty_builtin"
    tdir.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    Image.new("L", (256, 256), 25).save(buf, format="PNG")
    with sqlite3.connect(tdir / "rostov_slope.mbtiles") as db:
        db.execute("CREATE TABLE metadata(name TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE tiles(zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
        db.executemany("INSERT INTO metadata VALUES (?,?)", [
            ("region", "rostov"), ("encoding", "quantized_uint8"), ("minzoom", "6"), ("maxzoom", "10"),
        ])
        db.execute("INSERT INTO tiles VALUES (6, 39, 41, ?)", (buf.getvalue(),))
    tile_res = anon_client.get("/api/terrain/rostov/layers/slope/6/39/22.png")
    assert tile_res.status_code == 200
    assert tile_res.headers["content-type"].startswith("image/png")
