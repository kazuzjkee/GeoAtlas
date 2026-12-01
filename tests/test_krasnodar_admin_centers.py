"""The generated Krasnodar map uses one verified point per municipality."""

import json
import re
from pathlib import Path

import geopandas as gpd

from scripts.krasnodar_admin_centers import CENTERS_BY_LEGACY_OKTMO
from main import InteractiveAtlas


ROOT = Path(__file__).resolve().parents[1]
MAPS = ROOT / "public" / "maps"
SHAPES = ROOT / "Py_Geo" / "shape" / "krasnodar"


def test_centers_match_municipal_boundaries_and_point_attributes():
    boundaries = gpd.read_file(SHAPES / "boundary-3857.shp")
    points = gpd.read_file(SHAPES / "City-3857.shp").to_crs("EPSG:4326")
    metadata = json.loads((MAPS / "krasnodar_meta.json").read_text(encoding="utf-8"))
    centers = metadata["EMBEDDED_CENTERS"]

    assert set(boundaries.oktmo.astype(str)) == set(CENTERS_BY_LEGACY_OKTMO)
    assert len(centers) == len(boundaries)
    assert {c["municipality_oktmo"] for c in centers} == set(CENTERS_BY_LEGACY_OKTMO)
    assert len({(c["lat"], c["lon"]) for c in centers}) == len(centers)

    by_code = {c["municipality_oktmo"]: c for c in centers}
    for code, name_en in CENTERS_BY_LEGACY_OKTMO.items():
        matched = points[(points.NAME_EN == name_en) &
                         (points.oktmo.astype(str).str.startswith(code[:5]))]
        assert len(matched) == 1, (code, name_en)
        point = matched.iloc[0]
        center = by_code[code]
        assert center["name"] == point.NAME_RU
        assert center["status"] == point.OFFICIAL_S.removeprefix("ru:")
        assert abs(center["lat"] - point.geometry.y) < 1e-8
        assert abs(center["lon"] - point.geometry.x) < 1e-8

    assert by_code["03614000"]["status"] == "станица"
    assert by_code["03656000"]["status"] == "село"
    assert by_code["03633000"]["status"] == "посёлок городского типа"
    assert not {"Кабардинка", "Тамань", "Джубга"} & {c["name"] for c in centers}


def test_generator_filters_source_points_by_municipality():
    atlas = InteractiveAtlas(region_key="krasnodar")
    atlas.add_districts()
    centers = atlas.add_district_centers()
    assert len(centers) == len(CENTERS_BY_LEGACY_OKTMO)
    assert set(centers.municipality_oktmo) == set(CENTERS_BY_LEGACY_OKTMO)
    assert len(set(centers.OSM_ID)) == len(centers)
    assert "Kabardinka" not in set(centers.NAME_EN)


def test_html_study_and_duel_metadata_use_same_center_set():
    metadata = json.loads((MAPS / "krasnodar_meta.json").read_text(encoding="utf-8"))
    html = (MAPS / "krasnodar_quiz_map.html").read_text(encoding="utf-8")
    embedded = json.loads(re.search(r"const EMBEDDED_CENTERS = (\[.*?\]);", html).group(1))
    assert embedded == metadata["EMBEDDED_CENTERS"]
    # Folium center marker tooltips use these exact point names.
    for center in embedded:
        assert f'"{center["name"]}"' in html
    assert len(re.findall(r'"icon": "star"', html)) == len(embedded)
    assert "GeoAtlasResources.deferLayer(" in html  # Hydrology stays deferred and initially visible.
    assert html.count("GeoAtlasResources.deferLayer(") == 2


def test_neighbor_descriptions_follow_municipal_link_not_polygon_containment():
    metadata = json.loads((MAPS / "krasnodar_meta.json").read_text(encoding="utf-8"))
    centers = {c["municipality_oktmo"]: c for c in metadata["EMBEDDED_CENTERS"]}
    boundaries = gpd.read_file(SHAPES / "boundary-3857.shp")
    neighbors = {n["name"]: n for n in metadata["EMBEDDED_NEIGHBORS"]}
    for _, boundary in boundaries.iterrows():
        code = str(boundary.oktmo)
        center = centers[code]
        assert neighbors[boundary.NAME]["center"].startswith(center["name"] + " (")
