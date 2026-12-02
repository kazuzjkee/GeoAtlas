"""Opt-in browser checks for the MapLibre 3D municipal statistical maps."""

import os
from pathlib import Path

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL for isolated browser checks")

CASES = [("rostov", 55), ("krasnodar", 44)]


def launch_browser(playwright, width, height=900, storage_state=None, accept_downloads=False):
    browser = playwright.chromium.launch(
        channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"),
        headless=True,
        args=["--enable-unsafe-swiftshader"],
    )
    context = browser.new_context(
        viewport={"width": width, "height": height},
        service_workers="block",
        storage_state=storage_state,
        accept_downloads=accept_downloads,
    )
    return browser, context, context.new_page()


def wait_ready(page, region):
    page.wait_for_function(
        "(region) => window._maps3dReady === true && window._maps3dDebug"
        " && window._maps3dDebug.getState().region === region",
        arg=region,
        timeout=60000,
    )
    assert page.locator("#m3d-fallback").is_hidden()
    assert page.locator("#m3d-error").is_hidden()


def open_settings(page):
    if not page.locator("#m3d-panel").is_visible():
        page.locator("#m3d-panel-toggle").click()
    assert page.locator("#m3d-panel").is_visible()


def select_rendered_territory(page):
    point = page.evaluate(
        """() => {
            const map = window._maps3dMap;
            const canvas = map.getCanvas();
            const rect = canvas.getBoundingClientRect();
            const width = canvas.clientWidth;
            const height = canvas.clientHeight;
            for (let fy = 0.2; fy <= 0.8; fy += 0.04) {
                for (let fx = 0.2; fx <= 0.8; fx += 0.04) {
                    const x = width * fx;
                    const y = height * fy;
                    const features = map.queryRenderedFeatures([x, y], {layers: ['m3d-extrusion', 'm3d-flat']});
                    if (features.length) {
                        return {x: rect.left + x, y: rect.top + y, oktmo: features[0].properties.oktmo,
                                name: features[0].properties.name};
                    }
                }
            }
            return null;
        }"""
    )
    if not point:
        return None
    page.mouse.click(point["x"], point["y"])
    page.wait_for_function(
        "(oktmo) => window._maps3dDebug.getState().selected?.oktmo === oktmo",
        arg=point["oktmo"],
        timeout=5000,
    )
    return page.evaluate("() => window._maps3dDebug.getState().selected")


@pytest.mark.parametrize("region,count", CASES)
@pytest.mark.parametrize("width", [390, 1366])
def test_maps3d_renders_extruded_polygons(region, count, width, tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser, context, page = launch_browser(driver, width)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + f"/maps3d?region={region}", wait_until="domcontentloaded")
        wait_ready(page, region)

        state = page.evaluate("() => window._maps3dDebug.getState()")
        assert state["layers"] == {"extrusion": True, "flat": True}
        assert state["summary"]["total"] == count
        assert state["summary"]["withData"] > 0
        assert state["pitch"] > 0

        rendered = page.evaluate(
            """() => {
                const map = window._maps3dMap;
                const features = map.queryRenderedFeatures({layers: ['m3d-extrusion']});
                return {count: features.length,
                        tallest: Math.max(...features.map(f => Number(f.properties.rawHeight) || 0))};
            }"""
        )
        assert rendered["count"] > 0, rendered
        assert rendered["tallest"] > 0, rendered

        assert page.locator("#m3d-legend-title").inner_text().strip()
        assert page.locator("#m3d-legend-note").inner_text().strip()
        assert page.locator("#m3d-legend-bar").evaluate("node => getComputedStyle(node).backgroundImage") != "none"

        overflow = page.evaluate("() => ({page: document.documentElement.scrollWidth, viewport: innerWidth})")
        assert overflow["page"] <= overflow["viewport"] + 1, overflow

        screenshot = Path(tmp_path) / f"maps3d_{region}_{width}.png"
        page.screenshot(path=str(screenshot), full_page=False)
        assert screenshot.stat().st_size > 30000
        assert errors == []
        browser.close()


def test_maps3d_switches_indicator_year_region_and_reuses_geometry():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser, context, page = launch_browser(driver, 1366)
        requests = []
        page.on(
            "request",
            lambda request: requests.append(request.url)
            if "/api/analytics/historical" in request.url
            else None,
        )
        page.goto(BASE + "/maps3d?region=rostov", wait_until="domcontentloaded")
        wait_ready(page, "rostov")
        open_settings(page)

        page.select_option("#m3d-indicator", "natural_growth")
        page.wait_for_function(
            "() => window._maps3dDebug.getState().summary?.indicator === 'natural_growth'",
            timeout=20000,
        )
        signed = page.evaluate("() => window._maps3dDebug.getState().summary")
        assert signed["signed"] is True
        assert signed["min"] < 0
        assert "Расходящаяся" in page.locator("#m3d-legend-note").inner_text()

        page.select_option("#m3d-year", "2023")
        page.wait_for_function("() => window._maps3dDebug.getState().year === 2023", timeout=10000)
        positive = page.evaluate("() => window._maps3dDebug.feature('60601000')")
        assert positive["value"] is not None
        assert positive["hasData"] is True
        assert positive["year"] == 2023
        assert positive["rawHeight"] > 0

        page.select_option("#m3d-indicator", "preschool_places")
        page.wait_for_function(
            "() => window._maps3dDebug.getState().summary?.indicator === 'preschool_places'"
            " && window._maps3dDebug.getState().year === 2025",
            timeout=20000,
        )
        missing = page.evaluate("() => window._maps3dDebug.getState().summary")
        assert missing["missing"] == 1
        absent = page.evaluate("() => window._maps3dDebug.feature('60652000')")
        assert absent["hasData"] is False
        assert absent["value"] is None
        assert absent["rawHeight"] == 0
        assert "1 из 55" in page.locator("#m3d-legend-missing").inner_text()
        assert "не заменены нулями" in page.locator("#m3d-legend-missing").inner_text()

        assert len(requests) == 1
        page.select_option("#m3d-region", "krasnodar")
        wait_ready(page, "krasnodar")
        open_settings(page)
        state = page.evaluate("() => window._maps3dDebug.getState()")
        assert state["summary"]["total"] == 44
        assert len(requests) == 2

        page.select_option("#m3d-region", "rostov")
        wait_ready(page, "rostov")
        open_settings(page)
        assert page.evaluate("() => window._maps3dDebug.getState().summary.total") == 55
        assert len(requests) == 2, requests
        browser.close()


def test_maps3d_camera_modes_theme_and_fullscreen():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser, context, page = launch_browser(driver, 1366)
        page.goto(BASE + "/maps3d?region=rostov", wait_until="domcontentloaded")
        wait_ready(page, "rostov")
        open_settings(page)

        page.click("#m3d-rotate-right")
        page.wait_for_function("() => Math.abs(window._maps3dMap.getBearing()) > 1", timeout=10000)
        page.click("#m3d-tilt-down")
        page.wait_for_function("() => window._maps3dMap.getPitch() < 48", timeout=10000)

        page.locator("#m3d-scale").evaluate(
            "node => { node.value = '2'; node.dispatchEvent(new Event('input', {bubbles: true})); }"
        )
        page.wait_for_function("() => window._maps3dDebug.getState().verticalScale === 2", timeout=5000)

        page.click("#m3d-mode")
        page.wait_for_function(
            "() => window._maps3dMap.getLayoutProperty('m3d-extrusion', 'visibility') === 'none'"
            " && window._maps3dMap.getPitch() < 1",
            timeout=10000,
        )
        assert page.get_attribute("#m3d-mode", "aria-pressed") == "true"
        page.click("#m3d-mode")
        page.wait_for_function(
            "() => window._maps3dMap.getLayoutProperty('m3d-extrusion', 'visibility') === 'visible'"
            " && window._maps3dMap.getPitch() > 10",
            timeout=10000,
        )

        page.click("#m3d-reset")
        page.wait_for_function(
            "() => Math.abs(window._maps3dMap.getBearing()) < 1 && window._maps3dMap.getPitch() > 40",
            timeout=10000,
        )

        page.click("#theme-toggle")
        page.wait_for_function(
            "() => document.documentElement.getAttribute('data-theme') === 'dark'"
            " && window._maps3dDebug.getState().basemapUrl.includes('World_Dark_Gray_Base')",
            timeout=5000,
        )
        assert "World_Dark_Gray_Base" in page.evaluate("() => window._maps3dMap.getSource('basemap').tiles[0]")

        page.click("#m3d-fullscreen")
        page.wait_for_function("() => document.fullscreenElement && document.fullscreenElement.id === 'm3d-shell'", timeout=5000)
        page.evaluate("() => document.exitFullscreen()")
        page.wait_for_function("() => !document.fullscreenElement", timeout=5000)
        browser.close()


@pytest.mark.parametrize("width", [320, 390])
def test_maps3d_mobile_panel_and_legend(width):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser, context, page = launch_browser(driver, width, height=820)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/maps3d?region=rostov", wait_until="domcontentloaded")
        wait_ready(page, "rostov")

        assert "open" not in (page.get_attribute("#m3d-panel", "class") or "")
        assert page.locator("#m3d-panel-toggle").is_visible()
        page.click("#m3d-panel-toggle")
        page.wait_for_function("() => document.getElementById('m3d-panel').classList.contains('open')", timeout=5000)

        box = page.locator("#m3d-panel").bounding_box()
        assert box and box["x"] >= -1 and box["x"] + box["width"] <= width + 1
        assert page.locator("#m3d-legend").is_visible()

        page.click("#m3d-panel-close")
        page.wait_for_function("() => !document.getElementById('m3d-panel').classList.contains('open')", timeout=5000)

        overflow = page.evaluate("() => ({page: document.documentElement.scrollWidth, viewport: innerWidth})")
        assert overflow["page"] <= overflow["viewport"] + 1, overflow
        assert errors == []
        browser.close()


def test_maps3d_selection_card_and_passport_transition():
    playwright = pytest.importorskip("playwright.sync_api")
    username = os.environ.get("GEOATLAS_BROWSER_USER")
    password = os.environ.get("GEOATLAS_BROWSER_PASSWORD")
    if not username or not password:
        pytest.skip("Synthetic browser account required")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"),
            headless=True,
            args=["--enable-unsafe-swiftshader"],
        )
        context = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        page = context.new_page()
        page.goto(BASE + "/", wait_until="domcontentloaded")
        status = page.evaluate(
            """async ({username, password}) => (await fetch('/api/auth/login', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({email: username, password})})).status""",
            {"username": username, "password": password},
        )
        assert status == 200

        page.goto(BASE + "/maps3d?region=rostov", wait_until="domcontentloaded")
        wait_ready(page, "rostov")
        selected = select_rendered_territory(page)
        assert selected and selected["oktmo"]
        page.locator("#m3d-card").wait_for(state="visible", timeout=5000)
        href = page.get_attribute("#m3d-card-open", "href")
        assert f"passport={selected['oktmo']}" in href
        assert "/map/rostov" in href
        assert "Аналитика района" == page.locator("#m3d-card-analytics").inner_text().strip().split(" ", 1)[-1]

        page.click("#m3d-card-open")
        page.wait_for_url("**/map/rostov?passport=*", timeout=30000)
        page.locator("#territory-passport-modal.open .passport-hero").wait_for(state="visible", timeout=30000)
        passport_state = page.evaluate("() => window._passportState")
        assert passport_state["regionKey"] == "rostov"
        assert passport_state["oktmo"] == selected["oktmo"]
        browser.close()
