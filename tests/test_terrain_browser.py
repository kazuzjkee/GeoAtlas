"""Opt-in end-to-end checks; requires both DEM archives in an isolated data volume."""

import os

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL with both DEM archives")


@pytest.mark.parametrize("region,lon,lat", [("rostov", 40.0, 47.0), ("krasnodar", 38.1578189, 44.8649528)])
@pytest.mark.parametrize("width", [320, 390, 768, 1366, 1920])
def test_terrain_modes_point_profile_and_layout(region, lon, lat, width, tmp_path):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"),
                                         headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": width, "height": 820}, service_workers="block", accept_downloads=True)
        errors = []
        terrain_requests = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda request: terrain_requests.append(request.url)
                if f"/api/terrain/{region}/tiles/" in request.url else None)
        page.goto(BASE + f"/maps3d?region={region}", wait_until="domcontentloaded", timeout=90000)
        page.wait_for_function("window._maps3dReady === true", timeout=60000)
        page.locator("#m3d-view-terrain").click()
        page.wait_for_function("window._maps3dDebug.getState().terrainReady === true", timeout=20000)
        assert page.evaluate("window._maps3dMap.getTerrain().exaggeration") == 1
        assert page.locator("#m3d-legend-note").inner_text().startswith("Аналитическая отмывка")

        page.evaluate("({lon, lat}) => window._maps3dMap.jumpTo({center:[lon,lat],zoom:9,pitch:55})",
                      {"lon": lon, "lat": lat})
        page.wait_for_timeout(1200)
        assert terrain_requests, "MapLibre did not request regional DEM tiles"
        if width <= 900:
            page.locator("#m3d-panel-toggle").click()
        else:
            page.locator("#m3d-panel-toggle").click()
        page.locator("#m3d-terrain-style").select_option("hypsometric")
        assert page.evaluate("window._maps3dMap.getLayoutProperty('m3d-hypsometric','visibility')") == "visible"
        assert page.locator("#m3d-legend-bar").is_visible()
        page.locator("#m3d-panel-close").click()

        position = page.evaluate("({lon,lat}) => {const p=window._maps3dMap.project([lon,lat]);return {x:p.x,y:p.y+document.querySelector('.top-navbar').getBoundingClientRect().height}}",
                                 {"lon": lon, "lat": lat})
        page.mouse.click(position["x"], position["y"])
        page.wait_for_function("document.getElementById('m3d-point').textContent.includes('веб-пиксель')", timeout=10000)
        assert "NoData" not in page.locator("#m3d-point").inner_text()
        assert page.locator("#m3d-point a").get_attribute("href").startswith(f"/map/{region}?passport=")

        page.locator("#m3d-panel-toggle").click()
        page.locator("#m3d-profile-toggle").click()
        page.mouse.click(position["x"], position["y"])
        page.mouse.click(position["x"] + 12, position["y"] + 12)
        page.locator("#m3d-profile").wait_for(state="visible", timeout=20000)
        assert "NoData:" in page.locator("#m3d-profile-summary").inner_text()
        with page.expect_download() as download_info:
            page.locator("#m3d-profile-export").click()
        assert download_info.value.suggested_filename.endswith(".csv")
        assert not errors
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.screenshot(path=str(tmp_path / f"terrain-{region}-{width}.png"))
        browser.close()


def test_terrain_region_switch_clears_previous_sources_and_keeps_hydrography():
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"),
                                         headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        page.goto(BASE + "/maps3d?region=rostov", wait_until="domcontentloaded", timeout=90000)
        page.wait_for_function("window._maps3dReady === true", timeout=60000)
        page.locator("#m3d-view-terrain").click()
        page.wait_for_function("window._maps3dDebug.getState().terrainReady === true", timeout=20000)
        page.locator("#m3d-panel-toggle").click()
        assert page.locator("#m3d-layer-rivers").is_checked()
        assert page.locator("#m3d-layer-water").is_checked()
        page.locator("#m3d-region").select_option("krasnodar")
        page.wait_for_function("window._maps3dDebug.getState().region === 'krasnodar' && window._maps3dDebug.getState().terrainReady === true", timeout=60000)
        assert "/krasnodar/tiles/" in page.evaluate("window._maps3dMap.getSource('m3d-dem').serialize().tiles[0]")
        assert page.evaluate("!!window._maps3dMap.getLayer('m3d-rivers') && !!window._maps3dMap.getLayer('m3d-water')")
        page.locator("#m3d-view-stat").click()
        assert page.evaluate("window._maps3dMap.getTerrain()") is None
        assert page.evaluate("window._maps3dMap.getSource('m3d-dem')") is None
        browser.close()


def test_mountain_and_lowland_heights_are_distinct():
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        page.goto(BASE + "/maps3d?region=krasnodar", wait_until="domcontentloaded", timeout=90000)
        page.wait_for_function("window._maps3dReady === true", timeout=60000)
        page.locator("#m3d-view-terrain").click()
        page.wait_for_function("window._maps3dDebug.getState().terrainReady === true", timeout=20000)
        heights = page.evaluate("""async () => {
            const a = await (await fetch('/api/terrain/krasnodar/point?lat=44.8649528&lon=38.1578189')).json();
            const b = await (await fetch('/api/terrain/krasnodar/point?lat=43.8&lon=40.2')).json();
            return [a.elevation_m,b.elevation_m];
        }""")
        assert heights[0] < 200 and heights[1] > 2000
        page.evaluate("window._maps3dMap.jumpTo({center:[40.2,43.8],zoom:10,pitch:65})")
        page.wait_for_timeout(1200)
        assert page.evaluate("window._maps3dMap.getTerrain().exaggeration") == 1
        browser.close()
