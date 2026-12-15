"""Opt-in visual and interaction checks for the landing presentation."""

import os
import tempfile
from pathlib import Path

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL for isolated browser checks")
SLIDES = [
    "hero-section",
    "regions-section",
    "passport-showcase-section",
    "features-bento",
    "dictionary-promo-section",
    "about-section",
]

DESKTOP_RESOLUTIONS = [
    (1024, 600),
    (1280, 720),
    (1366, 768),
    (1440, 900),
    (1536, 864),
    (1600, 900),
    (1920, 1080),
    (1920, 1200),
    (2560, 1080),
    (2560, 1440),
    (3440, 1440),
    (3840, 2160),
]

MOBILE_TABLET_RESOLUTIONS = [
    (320, 568),
    (390, 844),
    (768, 1024),
]


@pytest.mark.parametrize("width", [320, 390, 768, 1366, 1920, 2560])
def test_landing_sections_and_feature_cards(width):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": width, "height": 900}, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_function("Array.isArray(window.slideElementsList) && window.slideElementsList.length === 6")
        assert page.evaluate("slideElementsList.map(s => s.id || 'footer')") == SLIDES
        screenshot_dir = Path(tempfile.gettempdir()) / "geoatlas-390-landing-screenshots"
        screenshot_dir.mkdir(exist_ok=True)
        for theme in ("light", "dark"):
            page.evaluate("theme => document.documentElement.setAttribute('data-theme', theme)", theme)
            for index, slide in enumerate(SLIDES):
                if width >= 1024:
                    page.evaluate("index => goToSlide(index, { instant: true })", index)
                    page.wait_for_function("index => currentSlideIndex === index && !isSlideAnimating", arg=index)
                    assert page.locator(".hud-dot.active").get_attribute("data-slide") == str(index)
                else:
                    page.locator("#" + slide).scroll_into_view_if_needed()
                page.wait_for_timeout(120)
                page.screenshot(path=str(screenshot_dir / f"{width}-{theme}-{index}.png"))
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
            assert page.locator(".bento-card-12").evaluate("""card => {
                const bounds = card.getBoundingClientRect();
                return bounds.width >= 240 && [...card.children].every(child => {
                    const box = child.getBoundingClientRect();
                    const button = child.querySelector('a').getBoundingClientRect();
                    return box.left >= bounds.left - 2 && box.right <= bounds.right + 2 &&
                        button.left >= bounds.left - 2 && button.right <= bounds.right + 2;
                });
            }""")
        assert not errors, errors
        browser.close()


def test_landing_adaptive_fit_across_12_desktop_resolutions_zooms_and_mobile():
    """Verify genuine viewport fit (no clipping, no HUD overlap, no horizontal overflow) across 12 desktop/ultrawide resolutions, zooms, and mobile/tablet."""
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_function("Array.isArray(window.slideElementsList) && window.slideElementsList.length === 6")

        # 1. All 12 desktop/ultrawide resolutions
        for w, h in DESKTOP_RESOLUTIONS:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(80)
            for idx, slide_id in enumerate(SLIDES):
                page.evaluate("idx => goToSlide(idx, { instant: true })", idx)
                page.wait_for_function("idx => currentSlideIndex === idx && !isSlideAnimating", arg=idx)
                metrics = page.evaluate("""(idx) => {
                    const slide = window.slideElementsList[idx];
                    const nav = document.querySelector('header.top-navbar');
                    const hud = document.getElementById('hudNav');
                    const navRect = nav ? nav.getBoundingClientRect() : { height: 65, bottom: 65 };
                    const slideRect = slide.getBoundingClientRect();
                    const expectedH = window.innerHeight - navRect.height;
                    const hudRect = hud ? hud.getBoundingClientRect() : null;

                    const clipped = [];
                    const hudOverlaps = [];
                    const items = slide.querySelectorAll('h1, h2, h3, .region-card, .tool-bento-item, .learning-card, .passport-showcase-card, .footer-links-panel, .ga-btn, input');
                    for (const el of items) {
                        const style = getComputedStyle(el);
                        if (style.display === 'none' || style.visibility === 'hidden') continue;
                        const r = el.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0) continue;
                        if (r.top < navRect.bottom - 3 || r.bottom > window.innerHeight + 3 || r.left < -2 || r.right > window.innerWidth + 2) {
                            clipped.push({
                                tag: el.tagName,
                                cls: el.className,
                                top: Math.round(r.top),
                                bottom: Math.round(r.bottom),
                                navBottom: Math.round(navRect.bottom),
                                vh: window.innerHeight,
                            });
                        }
                        if (hudRect && hudRect.width > 0 && el.matches('.region-card, .tool-bento-item, .learning-card, .passport-showcase-card, .footer-links-panel, .ga-btn')) {
                            const overlapX = r.right > hudRect.left + 1 && r.left < hudRect.right - 1;
                            const overlapY = r.bottom > hudRect.top + 1 && r.top < hudRect.bottom - 1;
                            if (overlapX && overlapY) {
                                hudOverlaps.push({ cls: el.className, right: Math.round(r.right), hudLeft: Math.round(hudRect.left) });
                            }
                        }
                    }

                    return {
                        heightDiff: Math.abs(slideRect.height - expectedH),
                        overflowY: slide.scrollHeight - slide.clientHeight,
                        overflowX: document.documentElement.scrollWidth - window.innerWidth,
                        clippedCount: clipped.length,
                        clippedSample: clipped.slice(0, 3),
                        hudOverlaps,
                    };
                }""", idx)
                assert metrics["heightDiff"] <= 3, f"{w}x{h} slide {slide_id} heightDiff={metrics['heightDiff']}"
                assert metrics["overflowY"] <= 3, f"{w}x{h} slide {slide_id} overflowY={metrics['overflowY']}"
                assert metrics["overflowX"] <= 2, f"{w}x{h} slide {slide_id} overflowX={metrics['overflowX']}"
                assert metrics["clippedCount"] == 0, f"{w}x{h} slide {slide_id} clipped={metrics['clippedSample']}"
                assert not metrics["hudOverlaps"], f"{w}x{h} slide {slide_id} hudOverlaps={metrics['hudOverlaps']}"

        # 2. Browser zoom levels on 1920x1080 (effective logical viewports: 80%, 100%, 125%, 150%)
        for zoom_pct, eff_w, eff_h in [(80, 2400, 1350), (100, 1920, 1080), (125, 1536, 864), (150, 1280, 720)]:
            page.set_viewport_size({"width": eff_w, "height": eff_h})
            page.wait_for_timeout(60)
            for idx in (0, 2, 3, 5):
                page.evaluate("idx => goToSlide(idx, { instant: true })", idx)
                page.wait_for_function("idx => currentSlideIndex === idx && !isSlideAnimating", arg=idx)
                ov = page.evaluate("""(idx) => {
                    const s = window.slideElementsList[idx];
                    return {
                        y: s.scrollHeight - s.clientHeight,
                        x: document.documentElement.scrollWidth - window.innerWidth,
                    };
                }""", idx)
                assert ov["y"] <= 3, f"zoom {zoom_pct}% slide {idx} overflowY={ov['y']}"
                assert ov["x"] <= 2, f"zoom {zoom_pct}% slide {idx} overflowX={ov['x']}"

        # 3. Mobile & tablet fallback (no horizontal overflow, HUD hidden, mobile bar visible)
        for w, h in MOBILE_TABLET_RESOLUTIONS:
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(80)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), f"mobile {w}x{h} overflowX"
            assert page.locator("#hudNav").is_hidden(), f"HUD should be hidden on {w}x{h}"
            assert page.locator(".mobile-slide-bar").is_visible(), f"mobile bar should be visible on {w}x{h}"

        assert not errors, errors
        browser.close()


def test_landing_wheel_keyboard_fast_scroll_resize_and_modal():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_function("slideElementsList.length === 6")
        page.mouse.move(700, 420)
        page.mouse.wheel(0, 600)
        page.wait_for_function("currentSlideIndex === 1 && !isSlideAnimating")

        # Rapid wheel burst inertia guard: cannot skip multiple slides
        for _ in range(5):
            page.mouse.wheel(0, 600)
        page.wait_for_function("!isSlideAnimating")
        assert page.evaluate("currentSlideIndex") <= 2
        if page.evaluate("currentSlideIndex") == 1:
            page.wait_for_timeout(950)
            page.mouse.wheel(0, 600)
        page.wait_for_function("currentSlideIndex === 2 && !isSlideAnimating")

        # Keyboard End / Home / ArrowDown / ArrowUp
        page.keyboard.press("End")
        page.wait_for_function("currentSlideIndex === 5 && !isSlideAnimating")
        # Legal links reachable on final slide
        for href in ("/privacy", "/terms", "/licenses", "/legal"):
            assert page.locator(f"footer#about-section a[href='{href}']").is_visible()

        page.keyboard.press("ArrowUp")
        page.wait_for_function("currentSlideIndex === 4 && !isSlideAnimating")
        page.keyboard.press("Home")
        page.wait_for_function("currentSlideIndex === 0 && !isSlideAnimating")

        # Select a district by its real OKTMO, including the leading zero.
        page.locator('.hud-dot[data-slide="2"]').click()
        page.wait_for_function("currentSlideIndex === 2 && !isSlideAnimating")
        page.select_option("#ps-choice", "krasnodar:03601000")
        page.wait_for_function("document.getElementById('ps-title').textContent === 'Абинский район'")
        assert page.locator("#ps-map").get_attribute("href") == "/map/krasnodar?passport=03601000"
        assert "чел/км²" in page.locator("#ps-kpis").inner_text()
        assert page.locator("#ps-compare").is_visible()
        assert page.locator("#ps-timeline").is_visible()

        # HUD dot navigation
        page.locator('.hud-dot[data-slide="3"]').click()
        page.wait_for_function("currentSlideIndex === 3 && !isSlideAnimating")
        assert page.locator(".hud-dot.active").get_attribute("data-slide") == "3"

        # Resize preserves active slide and exact alignment
        for w, h in ((1920, 1080), (1366, 768), (1024, 600)):
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(120)
            assert page.evaluate("currentSlideIndex") == 3
            aligned = page.evaluate("""() => {
                const s = window.slideElementsList[3];
                const navH = document.querySelector('header.top-navbar').getBoundingClientRect().height;
                return Math.abs(s.getBoundingClientRect().top - navH);
            }""")
            assert aligned <= 3, f"resize {w}x{h} alignment drift {aligned}px"

        # Interactive input key isolation (ArrowDown inside #searchInput must not change slide)
        page.locator('.hud-dot[data-slide="1"]').click()
        page.wait_for_function("currentSlideIndex === 1 && !isSlideAnimating")
        page.locator("#searchInput").focus()
        page.keyboard.press("ArrowDown")
        page.wait_for_timeout(120)
        assert page.evaluate("currentSlideIndex") == 1

        # Modal wheel isolation
        page.evaluate("document.body.classList.add('modal-open')")
        before = page.evaluate("scrollY")
        page.mouse.wheel(0, 600)
        page.wait_for_timeout(150)
        assert page.evaluate("scrollY") == before
        page.evaluate("document.body.classList.remove('modal-open')")

        page.set_viewport_size({"width": 1366, "height": 768})
        page.locator("#ga-more-btn").wait_for(state="visible")
        page.locator('.hud-dot[data-slide="5"]').click()
        page.wait_for_function("currentSlideIndex === 5 && !isSlideAnimating")
        # Opening the sticky toolbar must not shift the underlying slide.
        final_y = page.evaluate("window.scrollY")
        page.click("#ga-more-btn")
        assert page.locator("#ga-more-menu").is_visible()
        page.keyboard.press("Escape")
        assert page.evaluate("window.scrollY") == final_y
        assert page.evaluate("document.activeElement.id") == "ga-more-btn"

        assert not errors, errors
        browser.close()


def test_landing_wheel_reaches_every_section_in_both_directions():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, service_workers="block")
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.wait_for_function("slideElementsList.length === 6")
        page.mouse.move(700, 420)
        for direction, destination in ((1, 5), (-1, 0)):
            visited = {page.evaluate("currentSlideIndex")}
            for _ in range(25):
                previous = page.evaluate("currentSlideIndex")
                page.mouse.wheel(0, direction * 650)
                page.wait_for_timeout(1000)
                current = page.evaluate("currentSlideIndex")
                assert 0 <= direction * (current - previous) <= 1
                visited.add(current)
                if current == destination:
                    break
            assert current == destination
            assert visited == set(range(6))
        browser.close()
