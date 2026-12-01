"""Opt-in regression against an isolated local server and synthetic account."""

import os
import re
from pathlib import Path

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(not BASE, reason="Isolated browser server required")


@pytest.fixture(scope="module")
def hydro_auth_state():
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
        assert page.evaluate("""async ({username,password}) => (await fetch('/api/auth/login', {
            method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({email:username,password})})).status""",
            {"username": username, "password": password}) == 200
        state = context.storage_state()
        browser.close()
        return state


@pytest.mark.parametrize("region,width", [("rostov", 390), ("rostov", 1366),
                                          ("krasnodar", 390), ("krasnodar", 1366)])
def test_folium_hydrography_loads_immediately_and_puzzle_stays_lazy(region, width, hydro_auth_state):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        context = browser.new_context(viewport={"width": width, "height": 850}, service_workers="block",
                                      storage_state=hydro_auth_state)
        page = context.new_page()
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        page.goto(BASE + f"/map/{region}", wait_until="domcontentloaded")
        page.locator(".leaflet-container").first.wait_for(timeout=20000)
        page.wait_for_function("getComputedStyle(document.querySelector('#map-loader')).display === 'none'", timeout=20000)
        page.evaluate("closeWelcomeModal()")
        assert not any(f"/api/region/{region}/puzzle" in url for url in requests)
        html = (Path(__file__).resolve().parents[1] / "public" / "maps" /
                f"{region}_quiz_map.html").read_text(encoding="utf-8")
        layers = re.findall(r'GeoAtlasResources\.deferLayer\(\s*[^,]+,\s*(geo_json_[a-f0-9]+),', html)
        assert len(layers) == 2
        page.wait_for_function("names => names.every(name => window[name]?.getLayers().length > 0)", arg=layers, timeout=45000)
        for kind in ("water_bodies", "rivers"):
            assert len([url for url in requests if f"{region}_{kind}_" in url]) == 1
        for label in ("Водоемы", "Реки"):
            overlay = page.locator(".leaflet-control-layers-overlays label", has_text=label).locator("input")
            assert overlay.is_checked()
            overlay.evaluate("element => element.click()")
            assert not overlay.is_checked()
            overlay.evaluate("element => element.click()")
            assert overlay.is_checked()
        for kind in ("water_bodies", "rivers"):
            assert len([url for url in requests if f"{region}_{kind}_" in url]) == 1
        page.evaluate("async () => await startPuzzleMode()")
        assert len([url for url in requests if f"/api/region/{region}/puzzle" in url]) == 1
        browser.close()


def test_practicum_503_is_error_and_retry_recovers():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        page = browser.new_page(service_workers="block")
        page.route("**/api/practicum/tasks?**", lambda route: route.fulfill(status=503, body='{}'))
        page.goto(BASE + "/practicum", wait_until="domcontentloaded")
        page.wait_for_function("document.querySelector('#prac-counter')?.textContent.includes('Ошибка загрузки')", timeout=15000)
        assert "0 / 0" not in page.locator("#prac-counter").inner_text()
        assert "HTTP 503" in page.locator("#prac-prompt").inner_text()
        page.unroute("**/api/practicum/tasks?**")
        page.evaluate("loadPracticum()")
        page.wait_for_function("document.querySelector('#prac-counter').textContent.includes('/')", timeout=15000)
        browser.close()


def test_historical_region_reuses_geometry_after_year_change():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        page = browser.new_page(service_workers="block")
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        page.goto(BASE + "/analytics?tab=historical", wait_until="domcontentloaded")
        page.locator("#hist-map .geoatlas-map-legend").wait_for(timeout=15000)
        initial = len([url for url in requests if "/api/analytics/geometry?region=rostov" in url])
        assert initial == 1
        page.locator("#hist-mode").select_option("diff")
        page.locator("#hist-year-b").select_option("2023")
        assert len([url for url in requests if "/api/analytics/geometry?region=rostov" in url]) == initial
        browser.close()


def test_slow_comparison_response_cannot_replace_new_selection():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        page = browser.new_page(service_workers="block")
        page.goto(BASE + "/analytics?tab=compare", wait_until="domcontentloaded")
        page.locator("#cmp-table-body tr").first.wait_for(timeout=15000)
        expected = page.evaluate("""async () => {
            const items = ['rostov:60601000', 'rostov:60701000'].join(',');
            const url = indicator => `/api/analytics/compare?items=${encodeURIComponent(items)}&indicator=${indicator}`;
            const first = await (await fetch(url('population_avg'))).json();
            const second = await (await fetch(url('investments_per_capita'))).json();
            const original = window.fetch;
            let count = 0;
            window.fetch = (input, options) => {
                if (!String(input).includes('/api/analytics/compare?')) return original(input, options);
                const data = ++count === 1 ? first : second;
                return new Promise(resolve => setTimeout(() => resolve(new Response(JSON.stringify(data),
                    {status:200, headers:{'Content-Type':'application/json'}})), count === 1 ? 300 : 10));
            };
            document.querySelector('#cmp-indicator').value = 'population_avg';
            runComparison();
            document.querySelector('#cmp-indicator').value = 'investments_per_capita';
            runComparison();
            return second.territories[0].selected_year_value;
        }""")
        page.wait_for_timeout(450)
        actual = page.evaluate("Chart.getChart(document.getElementById('cmp-bar-chart')).data.datasets[0].data[0]")
        assert actual == expected
        browser.close()
