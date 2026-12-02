"""Opt-in browser checks for municipal passport modal, mobile layout and PDF export."""

import os
from pathlib import Path

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL for isolated browser checks")

CASES = [
    ("rostov", "60601000"),
    ("krasnodar", "03601000"),
]


@pytest.fixture(scope="module")
def passport_auth_state():
    playwright = pytest.importorskip("playwright.sync_api")
    username = os.environ.get("GEOATLAS_BROWSER_USER")
    password = os.environ.get("GEOATLAS_BROWSER_PASSWORD")
    if not username or not password:
        pytest.skip("Synthetic browser account required")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True
        )
        context = browser.new_context(service_workers="block")
        page = context.new_page()
        page.goto(BASE + "/", wait_until="domcontentloaded")
        status = page.evaluate(
            """async ({username, password}) => (await fetch('/api/auth/login', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({email: username, password})})).status""",
            {"username": username, "password": password},
        )
        assert status == 200
        state = context.storage_state()
        browser.close()
        return state


def open_passport_map(page, region, oktmo):
    page.goto(BASE + f"/map/{region}", wait_until="domcontentloaded")
    page.locator(".leaflet-container").first.wait_for(timeout=25000)
    page.wait_for_function(
        "getComputedStyle(document.querySelector('#map-loader')).display === 'none'",
        timeout=25000,
    )
    # The map opens a delayed welcome overlay; dismiss it after its timer fires.
    page.wait_for_timeout(700)
    page.evaluate("closeWelcomeModal()")
    page.locator("#welcome-modal").wait_for(state="hidden", timeout=5000)
    page.evaluate("async (oktmo) => { await openTerritoryPassport(oktmo, ''); }", oktmo)
    page.locator("#territory-passport-modal.open").wait_for(state="visible", timeout=15000)
    page.locator(".passport-hero").wait_for(state="visible", timeout=25000)
    page.locator("#passport-mini-map.leaflet-container").wait_for(state="visible", timeout=25000)


@pytest.mark.parametrize("region,oktmo", CASES)
@pytest.mark.parametrize("width", [320, 390, 1366])
def test_passport_modal_layout_and_tabs(region, oktmo, width, passport_auth_state):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True
        )
        context = browser.new_context(
            viewport={"width": width, "height": 900},
            service_workers="block",
            storage_state=passport_auth_state,
        )
        page = context.new_page()
        profile_responses = []
        page.on(
            "response",
            lambda response: profile_responses.append(response.status)
            if f"/api/passports/{region}/{oktmo}/profile" in response.url
            else None,
        )
        open_passport_map(page, region, oktmo)

        assert profile_responses == [200]

        modal = page.locator("#territory-passport-modal")
        assert modal.locator(".passport-title").inner_text().strip()
        assert modal.locator(".passport-kpi").count() >= 5
        assert modal.locator("#passport-mini-map.leaflet-container").count() == 1

        metrics = page.evaluate(
            """() => {
                const overlay = document.querySelector('#territory-passport-modal .passport-dialog');
                const box = overlay.getBoundingClientRect();
                return {page: document.documentElement.scrollWidth, viewport: innerWidth,
                        left: box.left, right: box.right};
            }"""
        )
        assert metrics["page"] <= metrics["viewport"] + 1, metrics
        assert metrics["left"] >= -1 and metrics["right"] <= metrics["viewport"] + 1, metrics

        modal.locator('.passport-tab-btn[data-tab="nature"]').click()
        assert "ESA WorldCover" in modal.inner_text()
        assert modal.locator(".passport-class-table tbody tr").count() >= 5

        modal.locator('.passport-tab-btn[data-tab="sources"]').click()
        assert "Источники и методология" in modal.inner_text()
        assert modal.locator(".passport-class-table tbody tr").count() >= 8

        browser.close()


@pytest.mark.parametrize("region,district,expected_oktmo", [
    ("rostov", "Азовский район", "60601000"),
    ("krasnodar", "городской округ Краснодар", "03701000"),
])
def test_passport_opens_from_district_info_card(region, district, expected_oktmo, passport_auth_state):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True
        )
        context = browser.new_context(
            viewport={"width": 390, "height": 900},
            service_workers="block",
            storage_state=passport_auth_state,
        )
        page = context.new_page()
        page.goto(BASE + f"/map/{region}", wait_until="domcontentloaded")
        page.locator(".leaflet-container").first.wait_for(timeout=25000)
        page.wait_for_function(
            "getComputedStyle(document.querySelector('#map-loader')).display === 'none'",
            timeout=25000,
        )
        page.wait_for_timeout(700)
        page.evaluate("closeWelcomeModal()")
        page.locator("#welcome-modal").wait_for(state="hidden", timeout=5000)
        page.evaluate("name => showDistrictInfoCard(name)", district)

        trigger = page.locator("#district-info-card #btn-open-passport")
        trigger.wait_for(state="visible", timeout=10000)
        trigger.click()
        page.locator("#territory-passport-modal.open .passport-hero").wait_for(state="visible", timeout=25000)
        state = page.evaluate("() => window._passportState")
        assert (state["regionKey"], state["oktmo"]) == (region, expected_oktmo)
        assert page.locator("#territory-passport-modal .passport-kpi").count() >= 5
        browser.close()


@pytest.mark.parametrize("region,oktmo", CASES)
def test_passport_pdf_export(region, oktmo, passport_auth_state, tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(
            channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True
        )
        context = browser.new_context(
            viewport={"width": 390, "height": 900},
            service_workers="block",
            accept_downloads=True,
            storage_state=passport_auth_state,
        )
        page = context.new_page()
        open_passport_map(page, region, oktmo)

        with page.expect_download(timeout=120000) as download_info:
            page.locator("#passport-pdf-btn").click()
        download = download_info.value
        target = Path(tmp_path) / f"{region}.pdf"
        download.save_as(target)

        data = target.read_bytes()
        assert data.startswith(b"%PDF-"), data[:8]
        assert len(data) > 20000
        assert data.count(b"/Type /Page") >= 1
        assert download.suggested_filename == f"GeoAtlas_{region}_{oktmo}.pdf"

        browser.close()
