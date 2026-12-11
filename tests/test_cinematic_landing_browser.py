"""Opt-in regression checks for the approved animated landing and its fallback."""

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
        page.goto(BASE + "/", wait_until="domcontentloaded")
        assert page.locator("#hero-section .hero-map-credit").is_visible()
        assert "не реальные данные DEM" in page.locator("#hero-section .hero-map-credit").inner_text()
        expected_asset = "geoatlas-hero-mobile.webp" if width < 1024 else "geoatlas-hero-visualization.webp"
        assert expected_asset in page.locator("#hero-map").evaluate(
            "e => getComputedStyle(e).backgroundImage")
        assert page.locator("#hero-section.scene-active").count() == 0
        assert page.locator("#hero-section .geo-scene-image").evaluate(
            "e => getComputedStyle(e).animationName") == "none"
        assert page.locator("#hero-section .hero-title").inner_text() == "GeoAtlas"
        assert page.locator("#hero-section .hero-subtitle").inner_text() == "География в новом измерении"
        for theme in ("light", "dark"):
            page.evaluate("theme => document.documentElement.setAttribute('data-theme', theme)", theme)
            assert page.locator("#hero-section .hero-btn-main").is_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
        assert not errors, errors
        context.close()
        browser.close()


def test_cinematic_animation_lifecycle_parallax_and_slide_navigation():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.locator("#hero-section.scene-active").wait_for(timeout=10000)
        assert page.locator("#hero-section .geo-scene-image").evaluate(
            "e => getComputedStyle(e).animationPlayState") == "running"
        first_frame = page.locator("#hero-section .geo-scene-image").evaluate(
            "e => getComputedStyle(e).transform")
        page.wait_for_timeout(1000)
        assert page.locator("#hero-section .geo-scene-image").evaluate(
            "e => getComputedStyle(e).transform") != first_frame
        title_before = page.locator(".hero-title").bounding_box()
        page.mouse.move(1100, 330)
        page.wait_for_function("document.querySelector('#hero-section').style.getPropertyValue('--scene-x') !== ''")
        assert page.locator(".hero-title").bounding_box() == title_before
        assert page.locator("#hero-map").evaluate("e => getComputedStyle(e).backgroundImage.includes('geoatlas-hero-visualization.webp')")
        page.evaluate("""() => {
            Object.defineProperty(document, 'hidden', { value: true, configurable: true });
            document.dispatchEvent(new Event('visibilitychange'));
        }""")
        page.wait_for_function("!document.querySelector('#hero-section').classList.contains('scene-active')")
        page.evaluate("""() => {
            Object.defineProperty(document, 'hidden', { value: false, configurable: true });
            document.dispatchEvent(new Event('visibilitychange'));
        }""")
        page.locator("#hero-section.scene-active").wait_for(timeout=10000)
        page.evaluate("goToSlide(1)")
        page.wait_for_function("currentSlideIndex === 1 && !isSlideAnimating")
        page.wait_for_function("!document.querySelector('#hero-section').classList.contains('scene-active')")
        page.evaluate("goToSlide(0)")
        page.locator("#hero-section.scene-active").wait_for(timeout=10000)
        assert not errors, errors
        browser.close()


def test_cinematic_catalog_uses_real_region_previews():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, reduced_motion="reduce",
                                service_workers="block")
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.locator("#regions-section").scroll_into_view_if_needed()
        cards = page.locator("#regionsGrid > .region-card")
        assert cards.count() == 2
        for slug, expected in (("rostov", "Ростовской"), ("krasnodar", "Краснодарского")):
            image = page.locator(f".region-preview img[src$='{slug}-region-preview.webp']")
            image.wait_for(state="visible")
            assert image.evaluate("e => e.complete && e.naturalWidth === 1200")
            assert expected in image.get_attribute("alt")
        assert "OpenStreetMap" in cards.first.inner_text()
        browser.close()


def test_cinematic_save_data_keeps_static_scene():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        page.add_init_script("Object.defineProperty(navigator, 'connection', {value: {saveData: true}})")
        page.goto(BASE + "/", wait_until="domcontentloaded")
        assert page.locator("#hero-section.scene-active").count() == 0
        assert page.locator(".geo-scene-image").evaluate(
            "e => getComputedStyle(e).animationPlayState") == "paused"
        assert page.locator("#hero-map").evaluate(
            "e => getComputedStyle(e).backgroundImage.includes('geoatlas-hero-visualization.webp')")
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
