"""Opt-in Playwright browser tests for /laboratory (GeoAtlas 2.3.0+)."""
from __future__ import annotations

import os
import pytest

BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL to run opt-in browser tests")


def test_laboratory_layers_drawing_analysis_and_responsive():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1366, "height": 860}, service_workers="block")
        page.goto(BASE + "/laboratory", wait_until="domcontentloaded")
        page.wait_for_function("() => window._labReady === true", timeout=25000)

        # Scenario 2: territory analysis on Krasnodar
        page.click('.lab-tab[data-tab="scenarios"]')
        page.locator("#lab-scenarios-list button").nth(1).click()
        page.locator("#lab-chart-elev").wait_for(state="visible", timeout=20000)

        # Scenario 1: cross-regional comparison
        page.click('.lab-tab[data-tab="scenarios"]')
        page.locator("#lab-scenarios-list button").nth(0).click()
        page.locator("#lab-chart-cmp").wait_for(state="visible", timeout=20000)

        for w in (320, 390, 768, 1366, 1920):
            page.set_viewport_size({"width": w, "height": 800})
            page.wait_for_timeout(200)
            ov = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 2")
            assert not ov, f"Horizontal overflow at {w}px"

        browser.close()
