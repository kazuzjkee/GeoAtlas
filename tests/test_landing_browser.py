"""Opt-in visual and interaction checks for the landing presentation."""

import os
import tempfile
from pathlib import Path

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL for isolated browser checks")
SLIDES = ["hero-section", "regions-section", "passport-showcase-section",
          "dictionary-promo-section", "sandbox-section", "features-bento",
          "architecture-section", "footer"]


@pytest.mark.parametrize("width", [320, 390, 768, 1366, 1920, 2560])
def test_landing_sections_and_feature_cards(width):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": width, "height": 900}, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        assert page.evaluate("slideElementsList.map(s => s.id || 'footer')") == SLIDES
        screenshot_dir = Path(tempfile.gettempdir()) / "geoatlas-232-landing-screenshots"
        screenshot_dir.mkdir(exist_ok=True)
        for theme in ("light", "dark"):
            page.evaluate("theme => document.documentElement.setAttribute('data-theme', theme)", theme)
            for index, slide in enumerate(SLIDES):
                if width >= 1024:
                    page.evaluate("index => goToSlide(index)", index)
                    page.wait_for_function("index => currentSlideIndex === index && !isSlideAnimating", arg=index)
                    assert page.locator(".hud-dot.active").get_attribute("data-slide") == str(index)
                else:
                    page.locator("#" + slide if slide != "footer" else ".footer").scroll_into_view_if_needed()
                page.wait_for_timeout(350)
                page.screenshot(path=str(screenshot_dir / f"{width}-{theme}-{index}.png"))
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
            assert page.locator(".bento-card-12:not(.cinematic-layer-card):not(.cinematic-sentinel-card)").evaluate("""card => {
                const bounds = card.getBoundingClientRect();
                return bounds.width >= 240 && [...card.children].every(child => {
                    const box = child.getBoundingClientRect();
                    const button = child.querySelector('a').getBoundingClientRect();
                    return box.left >= bounds.left - 2 && box.right <= bounds.right + 2 &&
                        button.left >= bounds.left - 2 && button.right <= bounds.right + 2;
                });
            }""")
            for card in page.locator(".cinematic-layer-card, .cinematic-sentinel-card").all():
                assert card.evaluate("e => e.getBoundingClientRect().right <= innerWidth + 2")
        assert not errors, errors
        browser.close()


def test_landing_wheel_keyboard_fast_scroll_and_modal():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_function("slideElementsList.length === 8")
        page.mouse.move(1100, 500)
        page.mouse.wheel(0, 600)
        page.wait_for_function("currentSlideIndex === 1 && !isSlideAnimating")
        for _ in range(5):
            page.mouse.wheel(0, 600)
        page.wait_for_function("!isSlideAnimating")
        assert page.evaluate("currentSlideIndex") <= 2  # rapid input cannot skip several slides
        if page.evaluate("currentSlideIndex") == 1:
            page.wait_for_timeout(1000)
            page.mouse.wheel(0, 600)
        page.wait_for_function("currentSlideIndex === 2 && !isSlideAnimating")
        page.keyboard.press("End")
        page.wait_for_function("currentSlideIndex === 7 && !isSlideAnimating")
        page.keyboard.press("Home")
        page.wait_for_function("currentSlideIndex === 0 && !isSlideAnimating")
        page.locator('.hud-dot[data-slide="5"]').click()
        page.wait_for_function("currentSlideIndex === 5 && !isSlideAnimating")
        page.evaluate("document.body.classList.add('modal-open')")
        before = page.evaluate("scrollY")
        page.mouse.wheel(0, 600)
        page.wait_for_timeout(150)
        assert page.evaluate("scrollY") == before
        page.evaluate("document.body.classList.remove('modal-open')")
        browser.close()


def test_landing_wheel_reaches_every_section_in_both_directions():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_function("slideElementsList.length === 8")
        page.mouse.move(1100, 500)
        for direction, destination in ((1, 7), (-1, 0)):
            visited = {page.evaluate("currentSlideIndex")}
            for _ in range(35):
                previous = page.evaluate("currentSlideIndex")
                page.mouse.wheel(0, direction * 650)
                page.wait_for_timeout(1050)
                current = page.evaluate("currentSlideIndex")
                assert 0 <= direction * (current - previous) <= 1
                visited.add(current)
                if current == destination:
                    break
            assert current == destination
            assert visited == set(range(8))
        browser.close()
