"""Opt in with the same disposable localhost server as the UX tests."""
import os
from urllib.parse import urlsplit

import pytest

from tests.test_ux_32_browser import BASE, _launch_browser, _seed_users_and_sessions
from help_center import GUIDES

pytestmark = pytest.mark.skipif(
    not BASE.startswith(("http://127.0.0.1:", "http://localhost:")) or not os.getenv("GEOATLAS_UX32_DATA_DIR"),
    reason="Requires an isolated live development server",
)


@pytest.fixture
def pages(monkeypatch):
    import server
    from playwright.sync_api import sync_playwright

    users = _seed_users_and_sessions(monkeypatch)
    errors = []
    with sync_playwright() as pw:
        browser = _launch_browser(pw)
        def make(role):
            ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
            if role:
                ctx.add_cookies([dict(name=server.SESSION_COOKIE_NAME, value=users[role][1], url=BASE)])
            page = ctx.new_page()
            page.set_default_timeout(15000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(BASE + "/help", wait_until="domcontentloaded")
            page.wait_for_selector("#task")
            return page
        yield make
        browser.close()
        assert not errors, errors


def test_help_navigation_search_tour(pages):
    from playwright.sync_api import expect
    page = pages(None)
    expect(page.locator("#ga-more-menu a[href='/help']")).to_have_count(1)
    expect(page.locator("footer a[href='/help']")).to_have_count(1)
    assert not page.locator('a[href="#admin"]').count()
    for term, keys in [("СРАВНИТЬ население", ["analytics", "timeline"]), ("НДВИ", ["remote"]),
                       ("ПРОФИЛЬ высот", ["topo"]), ("мэп студио", ["studio"])]:
        page.fill("#query", term)
        for key in keys:
            expect(page.locator(f'#results a[href="#{key}"]').first).to_be_visible()
    page.fill("#query", "абракадабра")
    expect(page.locator("#results")).to_contain_text("Совпадений нет")
    page.click('#lookup button')
    page.focus("#tour-start")
    page.keyboard.press("Enter")
    expect(page.locator("#start")).to_have_class("tour-target")
    page.click("#next")
    page.keyboard.press("Escape")
    expect(page.locator("#tour")).to_be_hidden()
    page.click("#tour-start")
    page.click("#skip")
    page.click("#tour-start")
    for width in (320, 390, 768, 1366, 1920):
        page.set_viewport_size(dict(width=width, height=820))
        page.emulate_media(color_scheme="dark" if width in (390, 1366) else "light")
        scroll_width = page.evaluate("document.documentElement.scrollWidth")
        assert scroll_width <= width + 1, (width, scroll_width)
        if width == 320:
            # Exercise wider font metrics even on desktops with narrow system fonts.
            spacing = page.add_style_tag(content=".brand-title, #auth-top-btn span {letter-spacing: 1px}")
            assert page.locator("#ga-mobile-toggle").evaluate("el => el.getBoundingClientRect().right <= innerWidth")
            spacing.evaluate("el => el.remove()")
        page.click("#next")
    expect(page.locator("#tour")).to_be_hidden()
    page.select_option("#task", "studio")
    page.click('#choice a')
    expect(page.locator("#open-tool")).to_have_attribute("href", "/login?next=%2Fstudio")
    page.click("#open-tool")
    page.wait_for_url("**/login?**")


def test_help_guide_destinations(pages):
    from playwright.sync_api import expect
    selectors = dict(account="form", home="#regions-section", maps=".leaflet-container", practice="#prac-region",
                     duel=".duel-top-btn", passport="#passport-modal-title", analytics="#hist-indicator",
                     terrain="#m3d-view-terrain", topo="#m3d-view-topo", timeline="#tl-indicator", studio="#st-indicator",
                     lab="#lab-region", remote="#rs-region", atlases="#at-q", education="#edu-join-token",
                     dictionary="#dict-search", export="#tl-csv", teaching="#edu-template",
                     manager="[data-tab=tab-maps]", data="[data-tab=tab-statistics]", admin="#tab-home-overview")
    for role in ("all", "teacher", "admin"):
        page = pages("student" if role == "all" else role)
        if role != "admin":
            expect(page.locator('#task option[value="data"]')).to_have_count(0)
        for g in GUIDES:
            if g["role"] != role:
                continue
            key = g["id"]
            page.goto(BASE + "/help#" + key, wait_until="domcontentloaded")
            expect(page.locator("#guide h2")).to_have_text(g["title"])
            if g["picture"]:
                page.click(".preview")
                page.wait_for_function("document.getElementById('large').naturalWidth>0")
                page.keyboard.press("Escape")
            page.click("#open-tool")
            page.wait_for_url(lambda url: urlsplit(url).path == urlsplit(g["url"]).path)
            if key == "admin":
                page.click("[data-tab=tab-home-overview]")
            target = page.locator(selectors[key]).first
            expect(target, key).to_be_visible()
            if key in ("manager", "data"):
                target.click()
            if key in ("terrain", "topo"):
                # The buttons exist before the async DEM request can fall back to statistics.
                expect(page.locator("#m3d-terrain-resolution")).to_contain_text("EGM2008", timeout=15000)
                expect(target, key).to_have_attribute("aria-pressed", "true")
            if key == "topo":
                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#m3d-terrain-resolution")).to_contain_text("EGM2008", timeout=15000)
                expect(target).to_have_attribute("aria-pressed", "true")
                if page.locator("#m3d-panel-toggle").get_attribute("aria-expanded") == "false":
                    page.click("#m3d-panel-toggle")
            if key in ("manager", "data", "teaching", "lab", "remote", "studio", "timeline", "topo", "education"):
                expect(page.locator(f'a.ga-help-link[href="/help#{key}"]')).to_be_visible()
            if key == "maps":
                page.check("#dont-show-welcome")
                page.click("#welcome-modal .btn-start")
                expect(page.locator("#welcome-modal")).to_be_hidden()
            elif key == "duel":
                target.click()
                expect(page.locator("#btn-create-duel-room")).to_be_visible()
            elif key == "dictionary":
                target.fill("рельеф")
                expect(page.locator("main")).to_contain_text("Рельеф")
            elif key == "timeline":
                page.select_option("#tl-year", "2022")
                page.click("#tl-next")
                expect(page.locator("#tl-year")).to_have_value("2023")
            elif key == "teaching":
                expect(page.locator('#edu-template option[value^="academic_"]')).to_have_count(8)
                page.select_option("#edu-template", "academic_change")
                expect(page.locator("#edu-asg-title")).to_have_value("Динамика населения Азовского района")
            elif key == "analytics":
                page.click("#tab-btn-compare")
                expect(page.locator("#cmp-t1")).to_have_value("rostov:60601000")
            elif key == "studio":
                page.select_option("#st-region", "krasnodar")
                page.select_option("#st-indicator", "population_density")
                expect(page.locator("#st-coverage")).to_contain_text("из 44", timeout=30000)
        page.context.close()
