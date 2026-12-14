"""Opt-in browser checks against an isolated local server."""

import os
import csv
import io
import re

import pytest
from PIL import Image


BASE = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL for local browser checks")


@pytest.mark.parametrize("width", [320, 390, 768, 1366, 1920])
def test_analytics_layout_themes_and_map_controls(width):
    playwright = pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import expect

    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900}, service_workers="block")
        page = context.new_page()
        page.goto(BASE + "/analytics?tab=compare", wait_until="domcontentloaded")
        expect(page.locator("#cmp-table-body tr").first).to_be_visible(timeout=15000)
        page.locator("#cmp-indicator").select_option("investments_per_capita")
        expect(page.locator("#cmp-line-chart")).to_be_visible()

        def check_layout():
            metrics = page.evaluate("""() => {
                const section = document.querySelector('#tab-compare').getBoundingClientRect();
                const cards = [...document.querySelectorAll('.compare-chart-card')].map(el => el.getBoundingClientRect());
                return {page: document.documentElement.scrollWidth, viewport: innerWidth,
                    section: {left: section.left, right: section.right},
                    cards: cards.map(card => ({left: card.left, right: card.right}))};
            }""")
            assert metrics["page"] <= metrics["viewport"] + 1, metrics
            assert all(card["left"] >= metrics["section"]["left"] - 1 and
                       card["right"] <= metrics["section"]["right"] + 1 for card in metrics["cards"]), metrics

        check_layout()
        page.locator("#theme-toggle").click()
        assert page.locator("html").get_attribute("data-theme") == "dark"
        check_layout()

        for tab, map_id in (("historical", "hist-map"), ("land-cover", "lc-map")):
            page.evaluate("name => switchAnalyticsTab('tab-' + name)", tab)
            map_box = page.locator("#" + map_id)
            legend = map_box.locator(".geoatlas-map-legend")
            expect(legend).to_be_attached(timeout=15000)
            expect(map_box.locator(".leaflet-control-attribution")).to_contain_text("Leaflet")
            zoom = map_box.locator(".leaflet-control-zoom")
            geometry = page.evaluate("""({mapId}) => {
                const root = document.getElementById(mapId);
                const a = root.getBoundingClientRect();
                const b = root.querySelector('.geoatlas-map-legend').getBoundingClientRect();
                const c = root.querySelector('.leaflet-control-zoom').getBoundingClientRect();
                return {map: {left:a.left,right:a.right,top:a.top,bottom:a.bottom},
                    legend:{left:b.left,right:b.right,top:b.top,bottom:b.bottom},
                    zoom:{left:c.left,right:c.right,top:c.top,bottom:c.bottom}};
            }""", {"mapId": map_id})
            assert geometry["legend"]["left"] >= geometry["map"]["left"] - 1
            assert geometry["legend"]["right"] <= geometry["map"]["right"] + 1
            overlap_x = min(geometry["legend"]["right"], geometry["zoom"]["right"]) - max(geometry["legend"]["left"], geometry["zoom"]["left"])
            overlap_y = min(geometry["legend"]["bottom"], geometry["zoom"]["bottom"]) - max(geometry["legend"]["top"], geometry["zoom"]["top"])
            assert overlap_x <= 1 or overlap_y <= 1, geometry

        page.locator("#lc-mode-sat-btn").click()
        expect(page.locator('#lc-map img[src*="/tiles/rostov/2021/"]').first).to_be_attached(timeout=15000)
        assert page.locator('#lc-map .leaflet-control-attribution').inner_text().find("ESA WorldCover") >= 0
        browser.close()


def test_historical_diff_downloads_match_visible_slice(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import expect

    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, accept_downloads=True, service_workers="block")
        page.goto(BASE + "/analytics?tab=historical", wait_until="domcontentloaded")
        expect(page.locator("#hist-map .geoatlas-map-legend")).to_be_visible(timeout=15000)
        page.locator("#hist-mode").select_option("diff")
        page.locator("#hist-year-b").select_option("2023")
        assert "2024" in page.locator("#hist-year-label").inner_text()
        fill_colors = set(page.locator("#hist-map path.leaflet-interactive").evaluate_all(
            "paths => paths.map(path => path.getAttribute('fill')).filter(Boolean)"))
        fill_colors = {tuple(bytes.fromhex(color[1:])) for color in fill_colors if re.fullmatch(r"#[0-9a-fA-F]{6}", color)}
        assert fill_colors
        with page.expect_download() as png_info:
            page.locator("#an-hist-ws-export-btn").click()
            page.locator('#an-hist-ws-export-menu [data-export-format="png"]').click()
        png_path = tmp_path / "historical.png"
        png_info.value.save_as(png_path)
        with Image.open(png_path) as image:
            assert image.size == (1200, 820)
            pixels = set(image.convert("RGB").getdata())
            assert fill_colors & pixels

        with page.expect_download() as csv_info:
            page.locator("#an-hist-ws-export-btn").click()
            page.locator('#an-hist-ws-export-menu [data-export-format="csv"]').click()
        csv_path = tmp_path / "historical.csv"
        csv_info.value.save_as(csv_path)
        rows = list(csv.DictReader(io.StringIO(csv_path.read_bytes().decode("utf-8-sig")), delimiter=";"))
        assert rows and {row["Год"] for row in rows} == {"2024"}
        assert {row["Базовый год"] for row in rows} == {"2023"}
        browser.close()


@pytest.fixture(scope="module")
def folium_auth_state():
    playwright = pytest.importorskip("playwright.sync_api")
    username = os.environ.get("GEOATLAS_BROWSER_USER")
    password = os.environ.get("GEOATLAS_BROWSER_PASSWORD")
    if not username or not password:
        pytest.skip("Synthetic browser account required")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        context = browser.new_context(service_workers="block")
        page = context.new_page()
        page.goto(BASE + "/", wait_until="domcontentloaded")
        login = page.evaluate("""async ({username, password}) => (await fetch('/api/auth/login', {method:'POST',
            headers:{'Content-Type':'application/json'},
            body:JSON.stringify({email:username, password})})).status""", {"username": username, "password": password})
        assert login == 200
        state = context.storage_state()
        browser.close()
        return state


@pytest.mark.parametrize("width", [320, 390, 768, 1366, 1920])
def test_practicum_and_folium_legends_keep_attribution(width, folium_auth_state):
    playwright = pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import expect

    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900},
                                      service_workers="block", storage_state=folium_auth_state)
        page = context.new_page()
        page.goto(BASE + "/practicum", wait_until="domcontentloaded")
        practicum = page.locator("#prac-map")
        expect(practicum.locator(".geoatlas-map-legend")).to_be_attached(timeout=15000)
        expect(practicum.locator(".leaflet-control-attribution")).to_contain_text("Leaflet")

        page.goto(BASE + "/map/rostov", wait_until="domcontentloaded")
        leaflet = page.locator(".leaflet-container").first
        expect(leaflet).to_be_visible(timeout=20000)
        expect(leaflet.locator(".geoatlas-map-legend")).to_be_attached(timeout=20000)
        expect(leaflet.locator(".leaflet-control-attribution")).to_contain_text("Leaflet")
        assert leaflet.locator(".leaflet-attribution-flag:visible").count() == 0
        browser.close()
