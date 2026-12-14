"""Opt-in Chrome/Chromium checks against a running GeoAtlas instance."""
import os
import re

import pytest
from PIL import Image


BASE_URL = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(not BASE_URL, reason="Set GEOATLAS_BROWSER_URL for real browser checks")


@pytest.fixture(scope="module")
def browser():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL"))
        yield browser
        browser.close()


@pytest.mark.parametrize("width", [390, 1366])
def test_regional_raster_switch_and_png(browser, tmp_path, width):
    from playwright.sync_api import expect

    mobile = width < 768
    with browser.new_context(
        viewport={"width": width, "height": 844 if mobile else 900},
        is_mobile=mobile,
        has_touch=mobile,
        service_workers="block",
        ignore_https_errors=True,
    ) as context:
        page = context.new_page()
        page.goto(f"{BASE_URL}/analytics?tab=land-cover", wait_until="domcontentloaded")
        legend = page.locator("#lc-map .geoatlas-map-legend")
        expect(legend).to_be_visible(timeout=15000)
        if mobile:
            page.locator("#tab-land-cover .mobile-filter-toggle").click()
        page.locator("#lc-mode-sat-btn").click()
        year = page.locator("#lc-year")
        region = page.locator("#lc-region")
        category = page.locator("#lc-class")
        category.select_option("all")
        raster_tiles = page.locator("#lc-map .worldcover-tile-layer img")
        expected_tiles = page.locator('#lc-map img[src*="/tiles/rostov/2021/"]')
        expect(expected_tiles.first).to_be_attached()

        # A point reply from the old region must never replace the reset panel.
        pending_point = []
        page.route("**/api/analytics/land-cover/point?*", lambda route: pending_point.append(route))
        with page.expect_request(lambda req: "/land-cover/point?" in req.url and "region=rostov" in req.url):
            page.locator("#lc-map").click()
        expect(page.locator("#lc-pt-title")).to_contain_text("Чтение")
        pending_region = []
        page.route("**/api/analytics/land-cover?region=krasnodar&include_geometry=false", lambda route: pending_region.append(route))
        with page.expect_request("**/api/analytics/land-cover?region=krasnodar&include_geometry=false"):
            region.select_option("krasnodar")
        expect(raster_tiles).to_have_count(0)
        expect(legend).not_to_be_visible()
        expect(page.locator("#lc-pt-title")).to_have_text("Выберите точку на карте")
        pending_region[0].continue_()
        expect(page.locator('#lc-map img[src*="/tiles/krasnodar/2021/"]').first).to_be_attached()
        expect(expected_tiles).to_have_count(0)
        assert len(pending_point) == 1
        page.unroute("**/api/analytics/land-cover/point?*")

        for selected_region, selected_year, class_id in [
            ("krasnodar", "2020", "80"),
            ("krasnodar", "2021", "80"),
            ("rostov", "2020", "40"),
            ("rostov", "2021", "40"),
        ]:
            region.select_option(selected_region)
            year.select_option(selected_year)
            category.select_option(class_id)
            expected = f"/tiles/{selected_region}/{selected_year}/"
            expect(raster_tiles.first).to_have_attribute("src", re.compile(re.escape(expected)))
            assert all(expected in src and f"class_id={class_id}" in src
                       for src in raster_tiles.evaluate_all("tiles => tiles.map(tile => tile.src)"))
            expect(legend.locator("li")).to_have_count(1)
            expect(page.locator("#lc-pt-title")).to_have_text("Выберите точку на карте")

            with page.expect_response(lambda res: "/land-cover/point?" in res.url) as reply:
                page.locator("#lc-map").click()
            point = reply.value.json()
            assert point["region"] == selected_region and point["year"] == selected_year
            assert f"class_id={class_id}" in reply.value.url
            expect(page.locator("#lc-pt-meta")).to_contain_text("z=11")

            with page.expect_download(timeout=30000) as info:
                with page.expect_request(lambda req: req.resource_type == "fetch"
                                         and req.url.startswith(BASE_URL)
                                         and expected in req.url and f"class_id={class_id}" in req.url):
                    page.locator("#an-lc-ws-export-btn").click()
                    page.locator('#an-lc-ws-export-menu [data-export-format="png"]').click()
            download = info.value
            assert download.suggested_filename == f"geoatlas_worldcover_{selected_region}_{selected_year}_{class_id}.png"
            output = tmp_path / download.suggested_filename
            download.save_as(output)
            with Image.open(output) as png:
                assert png.size == (1200, 842)
                raster = png.convert("RGBA").crop((30, 102, 1170, 688))
                colors = raster.getcolors(raster.width * raster.height)
                expected_rgb = {"80": (0, 100, 200), "40": (240, 150, 255)}[class_id]
                assert any(pixel[:3] == expected_rgb and pixel[3] == 204 and count > 1000
                           for count, pixel in colors)
                assert any(pixel[:3] == (51, 65, 85) and pixel[3] == 255 for _, pixel in colors)
                assert any(count > 1000 and pixel[3] == 0 for count, pixel in colors)

        category.select_option("all")
        expect(legend.locator("li")).to_have_count(11)
        with page.expect_download(timeout=30000) as info:
            page.locator("#an-lc-ws-export-btn").click()
            page.locator('#an-lc-ws-export-menu [data-export-format="png"]').click()
        output = tmp_path / info.value.suggested_filename
        info.value.save_as(output)
        with Image.open(output) as png:
            # The last three legend entries must be present too.
            pixels = png.convert("RGB")
            assert pixels.getpixel((416, 760)) == (0, 100, 200)
            assert pixels.getpixel((35, 784)) == (0, 207, 117)
            assert pixels.getpixel((416, 784)) == (250, 230, 160)
