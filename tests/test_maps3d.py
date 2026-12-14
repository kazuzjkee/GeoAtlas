"""Static, navigation, CSP and data-contract checks for the 3D statistical maps."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def test_maps3d_page_uses_pinned_maplibre_and_shared_nav(anon_client):
    response = anon_client.get("/maps3d")
    assert response.status_code == 200
    html = response.text
    assert "maplibre-gl@4.7.1" in html
    assert "/public/maps3d.css" in html
    assert "/public/maps3d.js" in html
    assert "/public/nav.css" in html
    assert "/public/nav.js" in html
    assert 'class="top-navbar" data-geoatlas-nav' in html
    assert 'id="m3d-map"' in html
    assert 'id="m3d-indicator"' in html
    assert 'id="m3d-year"' in html
    assert 'id="m3d-legend"' in html
    assert 'id="m3d-fallback"' in html
    assert "не высота рельефа" in html
    assert "maplibre-gl" in html
    assert "leaflet" not in html.lower()
    assert "puzzle" not in html.lower()


def test_maps3d_shared_navigation_links(anon_client):
    for route in ("/", "/analytics", "/dictionary", "/practicum"):
        response = anon_client.get(route)
        assert response.status_code == 200, route
        html = response.text
        assert 'class="top-navbar" data-geoatlas-nav' in html, route

    admin_html = (BASE_DIR / "admin.html").read_text(encoding="utf-8")
    assert 'class="top-navbar" data-geoatlas-nav' in admin_html
    nav_js = (BASE_DIR / "public" / "nav.js").read_text(encoding="utf-8")
    # The route has one definition and two render targets.
    assert nav_js.count("['/maps3d','maps3d',") == 1
    assert nav_js.count("${workspaceMenu(false)}") == 1
    assert nav_js.count("${workspaceMenu(true)}") == 1


def test_maps3d_javascript_contract(client):
    script = (BASE_DIR / "public" / "maps3d.js").read_text(encoding="utf-8")
    assert "fill-extrusion" in script
    assert "SIGNED_INDICATORS" in script
    assert "natural_growth" in script
    assert "migration_growth" in script
    assert "hasData" in script
    assert "AbortController" in script
    assert "setData" in script
    assert "destroy" in script
    assert "server.arcgisonline.com" in script
    assert "maplibre" in script.lower()

    css = (BASE_DIR / "public" / "maps3d.css").read_text(encoding="utf-8")
    assert ".m3d-panel" in css
    assert ".m3d-legend" in css
    assert '[data-theme="dark"]' in css


def test_maps3d_csp_allows_blob_workers(client):
    response = client.get("/maps3d")
    csp = response.headers.get("Content-Security-Policy", "")
    assert "worker-src 'self' blob:" in csp
    assert "https://cdn.jsdelivr.net" in csp
    assert "https://*.arcgisonline.com" in csp
    assert "connect-src *" not in csp


def test_maps3d_data_contract_covers_both_regions(anon_client):
    expected = {"rostov": 55, "krasnodar": 44}
    for region, count in expected.items():
        response = anon_client.get(f"/api/analytics/historical?region={region}")
        assert response.status_code == 200
        body = response.json()
        assert len(body["territories"]) == count
        assert len(body["features"]) == count
        assert body["years_by_indicator"]["population_avg"]
        assert body["years_by_indicator"]["natural_growth"]
        assert all(feature["oktmo"] for feature in body["features"])
        assert set(feature["oktmo"] for feature in body["features"]) == set(body["territories"])

        natural = [
            territory["indicators"]["natural_growth"]["series"].get(
                str(territory["indicators"]["natural_growth"]["latest_year"])
            )
            for territory in body["territories"].values()
        ]
        assert any(value is not None and value < 0 for value in natural), region

    rostov = anon_client.get("/api/analytics/historical?region=rostov").json()
    sovetsky = rostov["territories"]["60652000"]["indicators"]["preschool_places"]
    assert sovetsky["series"].get("2025") is None
    assert sovetsky["latest_value"] is not None
    assert rostov["years_by_indicator"]["preschool_places"][-1] == 2025
