"""Checks the pinned Adygea pilot and its default-off access boundary."""

import json
from pathlib import Path

import geopandas as gpd
from shapely.ops import unary_union

import server


ROOT = Path(__file__).resolve().parents[1]
SHAPES = ROOT / "Py_Geo" / "shape" / "adygey"
MAPS = ROOT / "public" / "maps"


def test_adygey_imported_geometry_and_links():
    manifest = json.loads((SHAPES / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["counts"]["region"] == 1
    assert manifest["counts"]["municipalities"] == 9
    assert manifest["counts"]["centers"] == 9
    assert manifest["source_sha256"] and manifest["reference_sha256"]
    assert manifest["licenses"]["geometry"] == "ODbL 1.0"

    region = gpd.read_file(SHAPES / "region.gpkg")
    districts = gpd.read_file(SHAPES / "municipalities.gpkg")
    centers = gpd.read_file(SHAPES / "centers.gpkg")
    assert region.crs == districts.crs == centers.crs
    assert districts.geometry.is_valid.all() and centers.geometry.is_valid.all()
    assert len(set(districts["oktmo"])) == 9
    assert set(centers["municipality_oktmo"]) == set(districts["oktmo"])
    config = json.loads((ROOT / "scripts" / "regions" / "adygey.json").read_text(encoding="utf-8"))
    assert {row["oktmo"] for row in config["municipalities"]} == set(districts["oktmo"])
    assert {str(row["center_node_id"]) for row in config["municipalities"]} == set(centers["OSM_ID"])
    assert region.to_crs(6933).geometry.iloc[0].symmetric_difference(
        unary_union(districts.to_crs(6933).geometry)).area < 1
    by_code = districts.set_index("oktmo")
    for _, center in centers.iterrows():
        assert by_code.loc[center["municipality_oktmo"]].geometry.covers(center.geometry)
    assert set(manifest["neighbors_by_oktmo"]) == set(districts["oktmo"])
    for code, linked in manifest["neighbors_by_oktmo"].items():
        for other in linked:
            assert code in manifest["neighbors_by_oktmo"][other]
            assert by_code.loc[code].geometry.boundary.intersection(
                by_code.loc[other].geometry.boundary).length > 0
    assert gpd.read_file(SHAPES / "rivers.gpkg").geometry.is_valid.all()
    assert gpd.read_file(SHAPES / "water_bodies.gpkg").geometry.is_valid.all()


def test_adygey_generated_metadata_and_hydro():
    meta = json.loads((MAPS / "adygey_meta.json").read_text(encoding="utf-8"))
    assert len(meta["EMBEDDED_DISTRICTS"]) == len(meta["EMBEDDED_CENTERS"]) == 9
    assert len(meta["EMBEDDED_PUZZLE_DATA"]) == len(meta["EMBEDDED_NEIGHBORS"]) == 9
    assert meta["SOURCE_INFO"]["source_date"] == "2026-12-01"
    assert meta["SOURCE_INFO"]["licenses"]["geometry"] == "ODbL 1.0"
    names = {item["name"] for item in meta["EMBEDDED_NEIGHBORS"]}
    for item in meta["EMBEDDED_NEIGHBORS"]:
        assert set(item["neighbors"]) <= names - {item["name"]}
        for neighbor in item["neighbors"]:
            reverse = next(other for other in meta["EMBEDDED_NEIGHBORS"] if other["name"] == neighbor)
            assert item["name"] in reverse["neighbors"]
    assert len(meta["EMBEDDED_RIVERS"]) > 0
    html = (MAPS / "adygey_quiz_map.html").read_text(encoding="utf-8")
    assert "OpenStreetMap</a> (ODbL 1.0)" in html
    assert "adygey_rivers_" in html and "adygey_water_bodies_" in html
    assert "map-resources.js" in html


def test_adygey_disabled_resources_and_enabled_learning_api(client, monkeypatch):
    assert server.ADYGEY_MAP_ENABLED is False
    for url in ("/map/adygey", "/adygey", "/public/maps/adygey_quiz_map.html",
                "/public/maps/adygey_meta.json", "/api/region/adygey/data",
                "/api/region/adygey/puzzle", "/api/region/context?region=adygey"):
        assert client.get(url).status_code == 503, url
    hydro_name = next(MAPS.glob("adygey_rivers_*.geojson.gz")).name
    assert client.get(f"/public/maps/{hydro_name}").status_code == 503
    hydro_url = f"/public/maps/{hydro_name[:-3]}"
    assert client.get(hydro_url).status_code == 503
    assert "adygey_quiz_map.html" not in {item["filename"] for item in client.get("/api/maps").json()}

    monkeypatch.setattr(server, "ADYGEY_MAP_ENABLED", True)
    assert client.get("/map/adygey").status_code == 200
    assert client.get(hydro_url).status_code == 200
    data = client.get("/api/region/adygey/data")
    assert data.status_code == 200
    assert len(data.json()["centers"]) == 9
    assert data.json()["source_info"]["licenses"]["geometry"] == "ODbL 1.0"
    puzzle = client.get("/api/region/adygey/puzzle")
    assert puzzle.status_code == 200 and len(puzzle.json()["puzzle_data"]) == 9
    assert client.get("/api/region/context?region=adygey").status_code == 200
