"""Hydrology topology, missing assets, and read-only API on synthetic fixtures."""

import gzip
import hashlib
import json

import pytest

import hydrology_core as core
import hydrology_runtime as hydro


def test_topology_upstream_downstream_and_cycle_rejection():
    links = {1: 0, 2: 1, 3: 1, 4: 2}
    core.validate_links(links)
    assert core.upstream_closure({1}, links) == {1, 2, 3, 4}
    assert core.upstream_closure({2}, links) == {2, 4}
    assert core.downstream_chain(4, links) == [4, 2, 1]
    with pytest.raises(ValueError, match="absent"):
        core.validate_links({1: 4})
    with pytest.raises(ValueError, match="Cycle"):
        core.validate_links({1: 2, 2: 1})


def test_morphometry_and_nodata():
    assert core.stream_density(8, 4) == 2
    assert core.stream_density(8, None) is None
    assert core.compactness(2 * (3.141592653589793 ** .5), 1) == pytest.approx(1)
    assert core.profile_summary([{"distance_m": 0, "elevation_m": 10},
                                 {"distance_m": 100, "elevation_m": None},
                                 {"distance_m": 200, "elevation_m": 8}]) == {
        "length_m": 200, "nodata_count": 1, "min_m": 8, "max_m": 10,
        "surface_fall_m": 2, "mean_surface_slope_m_per_km": 10}
    assert core.profile_summary([])["surface_fall_m"] is None


@pytest.fixture
def hydro_fixture(tmp_path, monkeypatch):
    square_a = {"type": "Polygon", "coordinates": [[[39, 47], [40, 47], [40, 48], [39, 48], [39, 47]]]}
    square_b = {"type": "Polygon", "coordinates": [[[39, 48], [40, 48], [40, 49], [39, 49], [39, 48]]]}
    line_a = {"type": "LineString", "coordinates": [[39.5, 48], [39.5, 47.5]]}
    line_b = {"type": "LineString", "coordinates": [[39.5, 48.5], [39.5, 48]]}
    data = {"version": "hydro-local-v1", "public_distribution": False,
            "source": {"source_resolution": "15 arc-seconds", "attribution": "HydroSHEDS v1 © WWF"},
            "regions": {"rostov": {"basin_ids": [1], "river_ids": [2]},
                        "krasnodar": {"basin_ids": [], "river_ids": []}},
            "basins": {"1": {"id": 1, "next_down": 0, "main_bas": 1, "pfaf_id": 11,
                              "sub_area_km2_source": 100, "up_area_km2_source": 200, "geometry": square_a},
                       "2": {"id": 2, "next_down": 1, "main_bas": 1, "pfaf_id": 12,
                              "sub_area_km2_source": 100, "up_area_km2_source": 100, "geometry": square_b}},
            "rivers": {"1": {"id": 1, "next_down": 0, "main_riv": 1, "length_km_source": 55,
                              "strahler_order_source": 2, "geometry": line_a},
                       "2": {"id": 2, "next_down": 1, "main_riv": 1, "length_km_source": 55,
                              "strahler_order_source": 1, "geometry": line_b}}}
    path = tmp_path / "hydro_local_v1.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as output:
        json.dump(data, output)
    path.with_suffix(".manifest.json").write_text(json.dumps({
        "version": data["version"], "size_bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}), encoding="utf-8")
    monkeypatch.setenv("GEOATLAS_HYDROLOGY_DIR", str(tmp_path))
    monkeypatch.setenv("GEOATLAS_HYDROLOGY_ENABLED", "1")
    return path


def test_private_resource_checksum_and_complete_basin(hydro_fixture):
    assert hydro.catalog()["regions"]["rostov"]["basin_count"] == 1
    result = hydro.basin("rostov", 1, include_geometry=True)
    assert result["upstream_subbasin_count"] == 2
    from pyproj import Geod
    geod = Geod(ellps="WGS84")
    expected = sum(abs(geod.polygon_area_perimeter([39, 40, 40, 39], [lat, lat, lat + 1, lat + 1])[0])
                   for lat in (47, 48)) / 1_000_000
    assert result["geometry_area_km2"] == pytest.approx(expected, rel=1e-6)
    assert result["river_length_km"] > 100
    assert result["river_density_km_per_km2"] > 0
    assert result["geometry"]["type"] in ("Polygon", "MultiPolygon")
    river = hydro.river("rostov", 2)
    assert river["downstream_reach_count"] == 2
    assert river["upstream_reach_count"] == 1
    with pytest.raises(KeyError):
        hydro.basin("krasnodar", 1)
    hydro_fixture.write_bytes(hydro_fixture.read_bytes() + b"tampered")
    with pytest.raises(ValueError, match="size differs"):
        hydro.load()


def test_hydrology_api_unavailable_and_enabled(anon_client, hydro_fixture, monkeypatch):
    monkeypatch.delenv("GEOATLAS_HYDROLOGY_ENABLED")
    assert anon_client.get("/hydrology").status_code == 200
    assert anon_client.get("/api/hydrology/catalog").json()["available"] is False
    assert anon_client.get("/api/hydrology/rostov/layers/basins").status_code == 503
    monkeypatch.setenv("GEOATLAS_HYDROLOGY_ENABLED", "1")
    assert anon_client.get("/api/hydrology/catalog").json()["available"] is True
    assert len(anon_client.get("/api/hydrology/rostov/layers/rivers").json()["features"]) == 1
    assert anon_client.get("/api/hydrology/rostov/basins/1").json()["upstream_subbasin_count"] == 2
    response = anon_client.get("/api/hydrology/rostov/basins/1.csv")
    assert response.status_code == 200 and "Густота сети" in response.text
    assert anon_client.get("/api/hydrology/krasnodar/basins/1").status_code == 404
    assert anon_client.get("/api/hydrology/unknown/layers/rivers").status_code == 400


def test_hydrology_context_profile_intersection_projects_and_passports(
    anon_client, student_client, client, hydro_fixture, monkeypatch
):
    # Downstream geometry and basin hierarchy fields
    basin_data = anon_client.get("/api/hydrology/rostov/basins/1?geometry=true").json()
    assert basin_data["next_down"] == 0
    assert basin_data["main_bas"] == 1
    assert basin_data["upstream_direct_ids"] == [2]

    river_data = anon_client.get("/api/hydrology/rostov/rivers/2?geometry=true").json()
    assert river_data["downstream_geometry"]["type"] == "MultiLineString"
    assert len(river_data["downstream_geometry"]["coordinates"]) == 2

    # Intersection with user polygon
    inter = anon_client.post(
        "/api/hydrology/rostov/basins/1/intersection",
        json={"geometry": {"type": "Polygon", "coordinates": [[[39.2, 47.2], [39.8, 47.2], [39.8, 47.8], [39.2, 47.8], [39.2, 47.2]]]}},
    )
    assert inter.status_code == 200
    inter_data = inter.json()
    assert 0 < inter_data["intersection_area_km2"] <= basin_data["geometry_area_km2"]
    assert inter_data["share_of_complete_basin_pct"] < 100

    # Context endpoint distinguishes full basin vs municipal/region part
    ctx = anon_client.get("/api/hydrology/rostov/basins/1/context")
    assert ctx.status_code == 200
    assert "не к полному" in ctx.json()["local_raster_limitation"] or "части водосбора" in ctx.json()["local_raster_limitation"]

    # River longitudinal profile (patch terrain.point so test runs without local DEM tiles)
    import terrain
    monkeypatch.setattr(terrain, "metadata", lambda r: {"minzoom": 6, "maxzoom": 11} if r == "rostov" else None)
    calls = {"n": 0}

    def fake_point(region, lat, lon, z):
        calls["n"] += 1
        return None if calls["n"] == 2 else max(5.0, 120.0 - calls["n"] * 2.0)

    monkeypatch.setattr(terrain, "point", fake_point)
    prof = anon_client.get("/api/hydrology/rostov/rivers/2/profile")
    assert prof.status_code == 200
    pdata = prof.json()
    assert pdata["nodata_count"] >= 1
    assert "Высота поверхности DSM" in pdata["limitation"]
    pcsv = anon_client.get("/api/hydrology/rostov/rivers/2/profile.csv")
    assert pcsv.status_code == 200 and "Высота поверхности DSM" in pcsv.text

    # Canonical project snapshot saved inside existing laboratory project model + Education templates
    proj = student_client.post(
        "/api/laboratory/projects",
        json={"title": "Гидро-тест", "region": "rostov", "state": {"hydrology": {"version": 1, "basin_id": 1, "river_id": 2}}},
    )
    assert proj.status_code == 200
    pid = proj.json()["project"]["id"]
    fetched_proj = student_client.get(f"/api/laboratory/projects/{pid}")
    assert fetched_proj.status_code == 200
    saved = fetched_proj.json()["project"]["state"]["hydrology"]
    assert saved["basin"]["upstream_subbasin_count"] == 2
    assert saved["river"]["downstream_reach_count"] == 2

    import server
    server.app.dependency_overrides[server.require_authenticated_user] = lambda: {"id": 999, "role": "teacher"}
    try:
        tpl_enabled = student_client.get("/api/education/templates").json()["templates"]
        assert any(t["id"] == "hydro_watershed" for t in tpl_enabled)
        monkeypatch.delenv("GEOATLAS_HYDROLOGY_ENABLED", raising=False)
        tpl_disabled = student_client.get("/api/education/templates").json()["templates"]
        assert not any(t["id"] == "hydro_watershed" for t in tpl_disabled)
    finally:
        server.app.dependency_overrides.clear()

    # Municipal passport hydrology: present when enabled, None when disabled
    oktmo = anon_client.get("/api/analytics/geometry?region=rostov").json()["features"][0]["oktmo"]
    p_disabled = anon_client.get(f"/api/passports/rostov/{oktmo}/profile").json()
    assert p_disabled["hydrology"] is None
    monkeypatch.setenv("GEOATLAS_HYDROLOGY_ENABLED", "1")
    p_enabled = anon_client.get(f"/api/passports/rostov/{oktmo}/profile").json()
    assert p_enabled["hydrology"] is not None
    assert p_enabled["hydrology"]["source_version"] == "hydro-local-v1"


def test_real_local_hydrology_dataset_integrity_and_connectivity(monkeypatch):
    from pathlib import Path
    real_path = Path(__file__).resolve().parents[1] / "geodata" / "hydrology" / "hydro_local_v1.json.gz"
    if not real_path.is_file():
        pytest.skip("Local private HydroSHEDS archive not staged")
    monkeypatch.setenv("GEOATLAS_HYDROLOGY_DIR", str(real_path.parent))
    monkeypatch.setenv("GEOATLAS_HYDROLOGY_ENABLED", "1")

    cat = hydro.catalog()
    assert cat["available"] is True
    assert cat["regions"]["rostov"]["basin_count"] == 30
    assert cat["regions"]["rostov"]["river_reach_count"] == 5060
    assert cat["regions"]["krasnodar"]["basin_count"] == 19
    assert cat["regions"]["krasnodar"]["river_reach_count"] == 3940

    data = hydro.load()
    assert len(data["basins"]) == 80
    assert len(data["rivers"]) == 30523
    basin_links = {int(k): int(v["next_down"]) for k, v in data["basins"].items()}
    # Basin archive preserves complete upstream closure; external downstream outlets are outside the subset
    internal_basin_links = {k: (v if v in basin_links else 0) for k, v in basin_links.items()}
    core.validate_links(internal_basin_links)
    core.validate_links({int(k): int(v["next_down"]) for k, v in data["rivers"].items()})

    for reg in ("rostov", "krasnodar"):
        bid = data["regions"][reg]["basin_ids"][0]
        b = hydro.basin(reg, bid, include_geometry=True)
        assert b["geometry_area_km2"] > 10 and b["river_length_km"] >= 0
        rid = data["regions"][reg]["river_ids"][0]
        r = hydro.river(reg, rid, include_geometry=True)
        assert r["downstream_reach_count"] >= 1 and r["downstream_geometry"]["coordinates"]
