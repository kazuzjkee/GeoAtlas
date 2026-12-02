"""Archived OSM pilot data must stay available for research, but never be served."""

import json
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.ops import unary_union

import main
import server


ROOT = Path(__file__).resolve().parents[1]
MAPS = ROOT / "public" / "maps"
ARCHIVES = {"adygey": 9, "volgograd": 38}
BLOCKED = (*ARCHIVES, "astrakhan", "stavropol")


@pytest.mark.parametrize("slug,count", ARCHIVES.items())
def test_archived_osm_geodata_and_import_configuration(slug, count):
    shapes = ROOT / "Py_Geo" / "shape" / slug
    config = json.loads((ROOT / "scripts" / "regions" / f"{slug}.json").read_text(encoding="utf-8"))
    manifest = json.loads((shapes / "manifest.json").read_text(encoding="utf-8"))
    region = gpd.read_file(shapes / "region.gpkg")
    districts = gpd.read_file(shapes / "municipalities.gpkg")
    centers = gpd.read_file(shapes / "centers.gpkg")
    assert len(region) == 1 and len(districts) == len(centers) == count
    assert set(districts.oktmo) == set(centers.municipality_oktmo)
    assert set(districts.oktmo) == {m["oktmo"] for m in config["municipalities"]}
    assert districts.geometry.is_valid.all() and centers.geometry.is_valid.all()
    assert region.to_crs(6933).geometry.iloc[0].symmetric_difference(
        unary_union(districts.to_crs(6933).geometry)).area < 1
    assert manifest["counts"]["municipalities"] == count
    assert manifest["licenses"]["geometry"] == "ODbL 1.0"


def test_only_approved_regions_are_registered_and_built():
    assert set(main.REGIONS_CONFIG) == {"rostov", "krasnodar", "russia"}
    assert set(server.REGIONS_INFO) >= {"rostov", "krasnodar", "russia"}
    assert not set(BLOCKED) & set(server.REGIONS_INFO)
    for slug in BLOCKED:
        assert not list(MAPS.glob(f"{slug}_*"))
    assert server.RUSSIA_MAP_ENABLED is False


@pytest.mark.parametrize("slug", BLOCKED)
def test_unreleased_regions_blocked_at_all_entry_points(client, student_client, slug, monkeypatch):
    monkeypatch.setenv(f"{slug.upper()}_MAP_ENABLED", "true")
    for url in (f"/map/{slug}", f"/region/{slug}", f"/{slug}",
                f"/public/maps/{slug}_quiz_map.html", f"/public/maps/{slug}_meta.json",
                f"/public/maps/{slug}_rivers_0123456789abcdef.geojson",
                f"/public/maps/{slug}_water_bodies_0123456789abcdef.geojson.gz",
                f"/api/region/{slug}/data", f"/api/region/{slug}/puzzle",
                f"/api/region/context?region={slug}"):
        assert client.get(url).status_code == 503, url
    assert student_client.post("/api/duel/create", json={
        "mode": "center", "region": slug, "host_name": "Test"
    }).status_code == 503
    assert f"{slug}_quiz_map.html" not in {row["filename"] for row in client.get("/api/maps").json()}


def test_approved_regions_and_hydrography_remain_available(client):
    for slug in ("rostov", "krasnodar"):
        assert client.get(f"/map/{slug}").status_code == 200
        assert client.get(f"/api/region/{slug}/data").status_code == 200
        hydro = next(MAPS.glob(f"{slug}_rivers_*.geojson.gz")).name[:-3]
        assert client.get(f"/public/maps/{hydro}").status_code == 200
    assert client.get("/map/russia").status_code == 503
