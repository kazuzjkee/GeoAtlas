import json
import re
from pathlib import Path

import folium
import pytest

from main import CARTO_MAP_ATTRIBUTION, InteractiveAtlas


ROOT = Path(__file__).resolve().parents[1]
LEGEND_DATA = re.compile(r'<script type="application/json" id="map-legend-items">([^<]+)</script>')


@pytest.mark.parametrize("page", ["analytics.html", "practicum.html"])
def test_leaflet_pages_load_shared_attribution_styles(anon_client, page):
    source = (ROOT / page).read_text(encoding="utf-8")
    assert source.count('href="/public/map-controls.css"') == 1
    css = anon_client.get("/public/map-controls.css")
    assert css.status_code == 200
    assert re.search(
        r"\.leaflet-control-attribution \.leaflet-attribution-flag\s*\{\s*display: none !important;",
        css.text,
    )
    assert not re.search(r"\.leaflet-control-attribution\s*\{[^}]*display:\s*none", css.text)


def test_cinematic_home_preserves_visible_dem_source_and_no_leaflet_dependency(anon_client):
    source = anon_client.get("/").text
    assert 'src="https://cdn.jsdelivr.net/npm/leaflet' not in source
    assert 'id="hero-terrain-map"' in source
    assert 'class="hero-map-credit"' in source
    assert "Copernicus DEM GLO-30" in source
    assert "DLR e.V." in source and "Airbus Defence and Space" in source


@pytest.mark.parametrize("region", ["rostov", "krasnodar", "russia"])
def test_folium_artifacts_match_the_generator_legend_and_keep_layer_attributions(region):
    atlas = InteractiveAtlas.__new__(InteractiveAtlas)
    atlas.map = folium.Map(tiles=None)
    atlas.add_legend()
    generated_legend = LEGEND_DATA.search(atlas.map.get_root().render())

    source = (ROOT / "public" / "maps" / f"{region}_quiz_map.html").read_text(encoding="utf-8")
    assert 'href="/public/map-controls.css"' in source
    assert 'src="/public/map-controls.js"' in source
    assert "my-attribution" not in source
    assert generated_legend is not None
    assert json.loads(LEGEND_DATA.search(source)[1]) == json.loads(generated_legend[1])
    attributions = [json.loads(value) for value in re.findall(r'"attribution":\s*("(?:[^"\\]|\\.)*")', source)]
    assert attributions.count(CARTO_MAP_ATTRIBUTION) == 2
    assert sum("GIS User Community" in value and "Esri" in value for value in attributions) == 2
