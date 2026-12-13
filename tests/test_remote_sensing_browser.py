"""Opt-in browser acceptance with independently installed Sentinel pilot assets."""

import os
from pathlib import Path
import tempfile

import pytest

BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE.startswith(("http://127.0.0.1:", "http://localhost:")),
                                reason="Use an isolated local server with Sentinel pilot assets")
SHOTS = Path(tempfile.gettempdir()) / "geoatlas-240-remote-sensing"


def test_real_pilot_maps_indices_comparison_export_and_responsive():
    playwright = pytest.importorskip("playwright.sync_api")
    SHOTS.mkdir(exist_ok=True)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1366, "height": 900},
                                service_workers="block", accept_downloads=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/remote-sensing", wait_until="domcontentloaded")
        page.locator("#rs-status").get_by_text("Пилотный спутниковый участок доступен.", exact=False).wait_for(timeout=30000)
        assert "S2B_37TEN_20250504_0_L2A" in page.locator("#rs-meta").inner_text()
        image = page.request.get(BASE + "/api/remote-sensing/image?region=rostov&period=spring&mode=natural")
        assert image.status == 200 and image.body().startswith(b"\x89PNG")
        page.screenshot(path=str(SHOTS / "rostov-natural.png"), full_page=True)
        page.locator("#rs-mode").select_option("ndvi")
        page.locator("#rs-compare").check()
        page.locator("#rs-difference").check()
        page.wait_for_function("document.querySelector('#rs-legend').textContent.includes('Разность NDVI')")
        assert page.request.get(BASE + "/api/remote-sensing/comparison?region=rostov&first=spring&second=summer&index=ndvi").json()["joint_valid_area_km2"] > 0
        page.locator("#rs-region").select_option("krasnodar")
        page.wait_for_function("document.querySelector('#rs-meta').textContent.includes('S2C_37TEK_20250419_0_L2A')")
        page.screenshot(path=str(SHOTS / "krasnodar-compare.png"), full_page=True)
        page.locator("#rs-compare").uncheck()
        page.locator("#rs-period").select_option("summer")
        page.locator("#rs-mode").select_option("false")
        with page.expect_download() as download:
            page.locator("#rs-png").click()
        assert Path(download.value.path()).read_bytes().startswith(b"\x89PNG")
        download.value.save_as(SHOTS / "satellite-export.png")
        page.locator("#rs-pdf").click()
        page.wait_for_function("document.querySelector('#rs-print-image').complete && document.querySelector('#rs-print-image').naturalWidth > 0")
        pdf = page.pdf(path=str(SHOTS / "satellite-report.pdf"), format="A4", landscape=True,
                       print_background=True)
        assert pdf.startswith(b"%PDF") and len(pdf) > 10_000
        with page.expect_response(lambda response: "/api/remote-sensing/image" in response.url and
                                  "mode=ndvi" in response.url and response.status == 200):
            page.locator("#rs-mode").select_option("ndvi")
        with page.expect_download() as index_download:
            page.locator("#rs-png").click()
        index_download.value.save_as(SHOTS / "satellite-ndvi-export.png")
        assert Path(index_download.value.path()).read_bytes().startswith(b"\x89PNG")
        page.evaluate("window.__previousPrintImage = document.querySelector('#rs-print-image').src")
        page.locator("#rs-pdf").click()
        page.wait_for_function("document.querySelector('#rs-print-image').src !== window.__previousPrintImage && document.querySelector('#rs-print-image').naturalWidth > 0")
        index_pdf = page.pdf(path=str(SHOTS / "satellite-ndvi-report.pdf"), format="A4",
                             landscape=True, print_background=True)
        assert index_pdf.startswith(b"%PDF")
        page.locator("#rs-fullscreen").click()
        page.wait_for_function("document.fullscreenElement !== null")
        page.evaluate("document.exitFullscreen()")
        for width in (320, 390, 768, 1366, 1920):
            page.set_viewport_size({"width": width, "height": 900})
            for theme in ("light", "dark"):
                page.evaluate("theme => document.documentElement.setAttribute('data-theme',theme)", theme)
                page.wait_for_timeout(100)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), (width, theme)
                page.screenshot(path=str(SHOTS / f"{width}-{theme}.png"), full_page=True)
        assert not errors, errors
        browser.close()


def test_laboratory_satellite_layer_and_numeric_polygon():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        page.goto(BASE + "/laboratory", wait_until="domcontentloaded")
        satellite = page.locator('#lab-layers-list input[data-lid="sentinel"]')
        group = page.locator('#lab-layers-list details:has(input[data-lid="sentinel"])')
        if page.locator("#lab-toggle-layers").get_attribute("aria-expanded") == "false":
            page.locator("#lab-toggle-layers").click()
        group.locator("summary").wait_for(timeout=30000)
        if not group.evaluate("el => el.open"):
            group.locator("summary").click()
        satellite.wait_for(timeout=30000)
        with page.expect_response(lambda r: "/api/remote-sensing/image?" in r.url and "mode=ndvi" in r.url) as image:
            satellite.check()
        assert image.value.status == 200 and satellite.is_checked()
        page.wait_for_function("document.querySelector('#lab-layers-notice').textContent === ''")
        assert page.request.get(BASE + "/api/remote-sensing/image?region=rostov&period=spring&mode=ndvi").status == 200
        geometry = {"type": "Polygon", "coordinates": [[[39.748, 47.179], [39.752, 47.179],
                    [39.752, 47.182], [39.748, 47.182], [39.748, 47.179]]]}
        response = page.request.post(BASE + "/api/remote-sensing/polygon", data={
            "region": "rostov", "period": "summer", "index": "ndvi", "geometry": geometry})
        assert response.status == 200
        result = response.json()
        assert result["mean"] is not None and result["valid_area_m2"] > 0
        assert result["scene_id"] == "S2A_37TEN_20250819_0_L2A"
        assert result["manifest_version"] == "sentinel-pilot-2025-v4"
        page.screenshot(path=str(SHOTS / "laboratory-sentinel.png"), full_page=True)
        browser.close()


def test_sentinel_overlay_on_real_dem():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        page.goto(BASE + "/maps3d?region=rostov&view=terrain&layer=sentinel", wait_until="domcontentloaded")
        page.locator("#m3d-panel-toggle").click()
        page.get_by_text("Sentinel-2 L2A · 2025-05-04", exact=False).wait_for(timeout=30000)
        assert page.request.get(BASE + "/api/terrain/rostov/metadata").status == 200
        page.screenshot(path=str(SHOTS / "terrain-sentinel-rostov.png"), full_page=True)
        page.locator("#m3d-sentinel-mode").select_option("ndvi")
        page.get_by_text("Sentinel-2 L2A · NDVI", exact=False).wait_for(timeout=10000)
        with page.expect_response(lambda response: "/api/remote-sensing/image" in response.url and
                                  "period=summer" in response.url and "mode=ndvi" in response.url and
                                  response.status == 200):
            page.locator("#m3d-sentinel-period").select_option("summer")
        page.get_by_text("Sentinel-2 L2A · 2025-08-19", exact=False).wait_for(timeout=10000)
        page.wait_for_timeout(500)
        page.screenshot(path=str(SHOTS / "terrain-sentinel-ndvi.png"), full_page=True)
        browser.close()
