"""Tests for GeoAtlas 2.2.5 contour MVT extraction, geodesic tools, and terrain topo APIs."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

import server
import terrain
import terrain_contours

BASE_DIR = Path(__file__).resolve().parent.parent


def _build_contours_mod():
    pytest.importorskip("contourpy")
    pytest.importorskip("rasterio")
    from scripts import build_contours
    return build_contours


def test_contour_extraction_tilted_plane_and_negative_elevations():
    """Known tilted plane with negative and positive elevations yields exact elev_m contours."""
    size = 128
    pad = 4
    n = size + 2 * pad
    # Ramp from -25 m (left) to +55 m (right)
    x_vals = np.linspace(-25.0, 55.0, n, dtype=np.float32)
    grid = np.broadcast_to(x_vals[None, :], (n, n)).copy()

    build_contours = _build_contours_mod()
    pbf = build_contours.extract_tile_contours_mvt(grid, step_m=10, pad_px=pad, extent=4096, simplify_tol=0.0)
    assert pbf is not None
    decoded = terrain_contours.decode_mvt_tile(pbf)
    assert len(decoded["layers"]) == 1
    layer = decoded["layers"][0]
    assert layer["name"] == "contours"
    elevs = sorted({f["properties"]["elev_m"] for f in layer["features"]})
    assert elevs == [-20, -10, 0, 10, 20, 30, 40, 50]
    for feat in layer["features"]:
        assert len(feat["lines"]) >= 1
        assert len(feat["lines"][0]) >= 2


def test_contour_extraction_nodata_no_artificial_edge_lines():
    """NaN NoData block must not produce false 0 m or border-closing contour lines."""
    size = 64
    pad = 4
    n = size + 2 * pad
    grid = np.full((n, n), 15.0, dtype=np.float32)
    # Right half is NoData (NaN)
    grid[:, n // 2:] = np.nan
    build_contours = _build_contours_mod()
    pbf = build_contours.extract_tile_contours_mvt(grid, step_m=10, pad_px=pad, extent=4096)
    assert pbf is None


def test_adjacent_tile_contour_consistency():
    """A continuous tilted surface across two adjacent tiles matches at the shared seam."""
    size = 64
    pad = 4
    # Full 2-tile wide grid with 2*pad margin
    full_w = 2 * size + 2 * pad
    full_h = size + 2 * pad
    yy, xx = np.mgrid[0:full_h, 0:full_w].astype(np.float32)
    full_grid = 5.0 + 0.5 * xx + 0.25 * yy

    left = full_grid[:, :size + 2 * pad]
    right = full_grid[:, size:2 * size + 2 * pad]

    build_contours = _build_contours_mod()
    d_left = terrain_contours.decode_mvt_tile(
        build_contours.extract_tile_contours_mvt(left, step_m=10, pad_px=pad, extent=4096, simplify_tol=0.0)
    )["layers"][0]["features"]
    d_right = terrain_contours.decode_mvt_tile(
        build_contours.extract_tile_contours_mvt(right, step_m=10, pad_px=pad, extent=4096, simplify_tol=0.0)
    )["layers"][0]["features"]

    # Find y-intercept at seam x=4096 on left tile vs x=0 on right tile for elev_m=40
    left_40 = [ln for f in d_left if f["properties"]["elev_m"] == 40 for ln in f["lines"]]
    right_40 = [ln for f in d_right if f["properties"]["elev_m"] == 40 for ln in f["lines"]]
    assert left_40 and right_40
    y_left_seam = min(left_40[0], key=lambda pt: abs(pt[0] - 4096))[1]
    y_right_seam = min(right_40[0], key=lambda pt: abs(pt[0] - 0))[1]
    assert abs(y_left_seam - y_right_seam) <= 32


def test_geodesic_distance_azimuth_area_and_perimeter():
    """WGS84 Vincenty distance/azimuth and authalic area match pyproj.Geod reference."""
    pyproj = pytest.importorskip("pyproj")
    geod = pyproj.Geod(ellps="WGS84")

    lat1, lon1 = 47.2225, 39.7187  # Rostov-on-Don
    lat2, lon2 = 45.0355, 38.9753  # Krasnodar
    dist, az1, az2 = terrain_contours.geodesic_distance_and_azimuth(lat1, lon1, lat2, lon2)
    ref_az1, ref_az2, ref_dist = geod.inv(lon1, lat1, lon2, lat2)
    ref_az1 %= 360.0
    ref_az2 %= 360.0

    assert abs(dist - ref_dist) < 0.05  # < 5 cm over ~250 km
    assert abs(az1 - ref_az1) < 1e-4
    assert abs(az2 - ref_az2) < 1e-4

    poly = [(47.0, 39.0), (47.0, 40.0), (48.0, 40.0), (48.0, 39.0)]
    area_m2, perim_m = terrain_contours.geodesic_polygon_area_m2_and_perimeter_m(poly)
    ref_area, ref_perim = geod.polygon_area_perimeter([p[1] for p in poly], [p[0] for p in poly])
    assert abs(area_m2 - abs(ref_area)) / abs(ref_area) < 0.002
    assert abs(perim_m - ref_perim) < 1.0


def test_real_contour_mbtiles_and_api_endpoints(monkeypatch):
    """Verify real contour MBTiles (if installed) and spot heights API for both regions."""
    spot_path = BASE_DIR / "public" / "maps" / "terrain_spot_heights.json"
    if not spot_path.is_file():
        pytest.skip("terrain_spot_heights.json not built")

    monkeypatch.setenv("GEOATLAS_TERRAIN_DIR", str(BASE_DIR / "geodata" / "terrain"))
    client = TestClient(server.app)

    for reg in ("rostov", "krasnodar"):
        sh = client.get(f"/api/terrain/{reg}/spot-heights")
        assert sh.status_code == 200
        sh_data = sh.json()
        assert len(sh_data["municipal_extremes"]) in (55, 44)
        assert len(sh_data["local_maxima"]) >= 20
        # Ensure no fake mountain/peak names were invented
        for pt in sh_data["local_maxima"]:
            assert "Гора" not in pt.get("label", "")
            assert pt["kind"] == "local_max_dsm"

        c_path = terrain.archive(reg, layer="contours")
        if not c_path.is_file():
            continue
        with closing(sqlite3.connect(f"{c_path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            z, col, row = db.execute("SELECT zoom_level, tile_column, tile_row FROM tiles WHERE zoom_level=10 LIMIT 1").fetchone()
            y = (1 << z) - 1 - row
        resp = client.get(f"/api/terrain/{reg}/contours/{z}/{col}/{y}.pbf")
        assert resp.status_code == 200
        assert resp.headers.get("content-encoding") == "gzip"
        decoded = terrain_contours.decode_mvt_tile(resp.content)
        assert decoded["layers"] and decoded["layers"][0]["name"] == "contours"
