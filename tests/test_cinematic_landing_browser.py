"""Opt-in regression checks for the real terrain scene and its lightweight fallback."""

import os
import base64

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL for isolated browser checks")


@pytest.mark.parametrize("width", [320, 390, 430, 768, 1366, 1920, 2560])
def test_cinematic_fallback_and_accessible_sources(width):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce",
                                      service_workers="block")
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/maplibre-gl.js", lambda route: route.abort())
        page.goto(BASE + "/", wait_until="domcontentloaded")
        assert page.locator("#hero-section .hero-map-credit").is_visible()
        assert "Copernicus DEM GLO-30" in page.locator("#hero-section .hero-map-credit").inner_text()
        assert "krasnodar-dem-scene.webp" in page.locator("#hero-map").evaluate(
            "e => getComputedStyle(e).backgroundImage")
        assert page.locator("#hero-terrain-map canvas").count() == 0
        for theme in ("light", "dark"):
            page.evaluate("theme => document.documentElement.setAttribute('data-theme', theme)", theme)
            assert page.locator("#hero-section .hero-btn-main").is_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
        assert not errors, errors
        context.close()
        browser.close()


def test_cinematic_dem_lifecycle_and_slide_navigation():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.locator("#hero-section.terrain-ready").wait_for(timeout=30000)
        assert page.locator("#hero-terrain-map canvas").count() == 1
        assert page.evaluate("() => {let s = window.maplibregl; return !!s && !!window.GeoAtlasCinematic}")
        page.evaluate("goToSlide(1)")
        page.wait_for_function("currentSlideIndex === 1 && !isSlideAnimating")
        page.locator("#hero-terrain-map canvas").wait_for(state="detached", timeout=10000)
        page.evaluate("goToSlide(0)")
        page.locator("#hero-section.terrain-ready").wait_for(timeout=30000)
        assert page.locator("#hero-terrain-map canvas").count() == 1
        assert not errors, errors
        browser.close()


def test_cinematic_real_river_overlay_toggle():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, reduced_motion="reduce",
                                service_workers="block")
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.evaluate("goToSlide(5)")
        river = page.locator(".cinematic-layer-rivers")
        river.scroll_into_view_if_needed()
        assert river.evaluate("e => e.complete && e.naturalWidth > 0")
        toggle = page.locator(".cinematic-layer-toggle")
        assert toggle.get_attribute("aria-pressed") == "true"
        toggle.click()
        assert toggle.get_attribute("aria-pressed") == "false"
        assert page.locator(".cinematic-layer-card").evaluate("e => e.classList.contains('rivers-off')")
        toggle.click()
        assert toggle.get_attribute("aria-pressed") == "true"
        browser.close()


def test_cinematic_sentinel_comparison_uses_same_origin_pilot_images():
    playwright = pytest.importorskip("playwright.sync_api")
    # A tiny image is only a network fixture. Dates, region and resolution are
    # read from the real catalog response, not invented by the page.
    pixel = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9lHqkAAAAASUVORK5CYII=")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, reduced_motion="reduce",
                                service_workers="block")

        def catalog_route(route):
            response = route.fetch()
            data = response.json()
            data["regions"]["krasnodar"]["summer"]["available"] = True
            route.fulfill(response=response, json=data)

        page.route("**/api/remote-sensing/catalog", catalog_route)
        page.route("**/api/remote-sensing/image?*", lambda route: route.fulfill(
            status=200, content_type="image/png", body=pixel))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.locator("#sentinel-landing-demo").scroll_into_view_if_needed()
        page.locator("#sentinel-landing-image:not([hidden])").wait_for(timeout=10000)
        assert "region=krasnodar" in page.locator("#sentinel-landing-image").get_attribute("src")
        assert "mode=natural" in page.locator("#sentinel-landing-image").get_attribute("src")
        page.locator("#sentinel-landing-demo [data-mode='ndvi']").click()
        page.wait_for_function("document.querySelector('#sentinel-landing-image')?.src.includes('mode=ndvi')")
        assert page.locator("#sentinel-landing-demo [data-mode='ndvi']").get_attribute("aria-pressed") == "true"
        assert "2025-07-28" in page.locator("#sentinel-landing-meta").inner_text()
        assert "20 м/пиксель" in page.locator("#sentinel-landing-meta").inner_text()
        browser.close()


def test_cinematic_short_desktop_keeps_controls_clear():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, reduced_motion="reduce",
                                service_workers="block")
        page.goto(BASE + "/", wait_until="domcontentloaded")
        assert page.evaluate("""() => {
            const metrics = document.querySelector('.hero-kpi-bar').getBoundingClientRect();
            const cue = document.querySelector('.hero-scroll-cue').getBoundingClientRect();
            return metrics.bottom + 12 < cue.top;
        }""")
        browser.close()
