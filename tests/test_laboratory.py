"""Tests for GeoAtlas 2.3.0 Spatial Laboratory (/laboratory) APIs, spatial engine, and DB isolation."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import auth_service
import db
import lab_engine
import server

BASE_DIR = Path(__file__).resolve().parent.parent


def test_geometry_validation_sanitization_and_limits():
    assert lab_engine.sanitize_text('<script>alert(1)</script><b>Test</b>') == "alert(1)Test"

    with pytest.raises(ValueError):
        lab_engine.validate_geometry({"type": "Point", "coordinates": [200.0, 47.0]})

    # > MAX_VERTICES (2000)
    ring = [[39.0 + i * 0.0001, 47.0] for i in range(2005)] + [[39.0, 47.0]]
    with pytest.raises(ValueError):
        lab_engine.validate_geometry({"type": "Polygon", "coordinates": [ring]})

    buf = lab_engine.build_buffer({"type": "Point", "coordinates": [39.7187, 47.2225]}, 5000.0)
    expected_km2 = 3.14159265 * 25.0  # pi * 5^2 = 78.54 km2
    assert abs(buf["area_km2"] - expected_km2) < 0.8


def test_laboratory_settlements_analyze_and_compare(monkeypatch):
    monkeypatch.setenv("GEOATLAS_TERRAIN_DIR", str(BASE_DIR / "geodata" / "terrain"))
    client = TestClient(server.app)

    assert client.get("/laboratory").status_code == 200

    for reg, poly in (
        ("rostov", {"type": "Polygon", "coordinates": [[[39.6, 47.1], [39.9, 47.1], [39.9, 47.3], [39.6, 47.3], [39.6, 47.1]]]}),
        ("krasnodar", {"type": "Polygon", "coordinates": [[[39.8, 44.1], [40.0, 44.1], [40.0, 44.3], [39.8, 44.3], [39.8, 44.1]]]}),
    ):
        st = client.get(f"/api/laboratory/settlements?region={reg}")
        assert st.status_code == 200
        assert st.json()["count"] > 1000

        an = client.post("/api/laboratory/spatial/analyze", json={"region": reg, "geometry": poly})
        assert an.status_code == 200, an.text
        d = an.json()
        assert d["area_km2"] > 100
        assert len(d["intersected_municipalities"]) >= 1
        assert len(d["nearest_settlements"]) == 5
        assert len(d["nearest_centers"]) >= 1
        if d["terrain"]:
            assert d["terrain"]["elev_mean_m"] is not None
        if d["worldcover"]:
            assert d["worldcover"]["coverage_pct"] > 0

    # Oversized polygon (> 50,000 km2) rejected
    huge = {"type": "Polygon", "coordinates": [[[36.0, 43.0], [45.0, 43.0], [45.0, 51.0], [36.0, 51.0], [36.0, 43.0]]]}
    assert client.post("/api/laboratory/spatial/analyze", json={"region": "rostov", "geometry": huge}).status_code == 400

    # Cross-regional comparison
    cmp_res = client.get("/api/laboratory/compare?items=rostov:60601000,krasnodar:03726000")
    assert cmp_res.status_code == 200
    assert cmp_res.json()["count"] == 2
    assert client.get("/api/laboratory/compare?items=rostov:60601000").status_code == 400


def test_lab_projects_migration_auth_and_user_isolation(tmp_path, monkeypatch):
    data_dir = tmp_path / "lab_data"
    data_dir.mkdir()
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))

    # Idempotent migration check
    db.init_db()
    db.init_db()

    # Unauthenticated blocked
    anon = TestClient(server.app)
    assert anon.get("/api/laboratory/projects").status_code == 401

    # User A creates project
    p1 = db.create_lab_project(101, "Исследование А", "Описание", "rostov", {"region": "rostov", "objects": []})
    assert db.get_lab_project(101, p1["id"]) is not None
    # User B cannot read, update, or delete User A's project
    assert db.get_lab_project(102, p1["id"]) is None
    assert db.update_lab_project(102, p1["id"], "Hack", "", "rostov") is None
    assert db.delete_lab_project(102, p1["id"]) is False
    # User A can update and delete
    assert db.update_lab_project(101, p1["id"], "Исследование А2", "Новое", "krasnodar") is not None
    assert db.delete_lab_project(101, p1["id"]) is True

    # Enforce 25-project limit per user
    for i in range(25):
        db.create_lab_project(101, f"P{i}", "", "rostov", {"region": "rostov"})
    with pytest.raises(ValueError):
        db.create_lab_project(101, "P26", "", "rostov", {"region": "rostov"})
