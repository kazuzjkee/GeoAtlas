"""One document, one geometry request and one context across analytics views."""
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.test_ux_32_browser import BASE, DATA_DIR, _launch_browser, _seed_users_and_sessions


@pytest.mark.skipif(not DATA_DIR or not BASE.startswith("http://127.0.0.1:"), reason="Isolated server required")
def test_territory_workspace(monkeypatch):
    from playwright.sync_api import sync_playwright, expect
    import server

    users = _seed_users_and_sessions(monkeypatch)
    with sync_playwright() as pw:
        browser = _launch_browser(pw)
        page = browser.new_page(service_workers="block")
        page.context.add_cookies([dict(name=server.SESSION_COOKIE_NAME, value=users["student"][1], url=BASE)])
        requests, errors = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: requests.append(r.url))
        page.set_default_timeout(12000)
        page.goto(BASE + "/analytics?tab=overview&region=rostov&oktmo=60601000&indicator=population_avg&year=2022")
        expect(page.locator("#an-summary")).to_contain_text("60601000")
        assert "passport=60601000" in page.locator("#an-passport").get_attribute("href")
        page.evaluate("window.originalDocument = document")
        page.click("#tab-btn-statistics")
        expect(page.locator("#an-rows tr")).to_have_count(55)
        page.fill("#an-filter", "60701000")
        page.locator("#an-rows button").click()
        page.click("#tab-btn-compare")
        expect(page.locator("#cmp-t1")).to_have_value("rostov:60701000")
        expect(page.locator("#cmp-year")).to_have_value("2022")
        page.click("#tab-btn-timeline")
        expect(page.locator("#tl-year")).to_have_value("2022", timeout=20000)
        page.select_option("#tl-year-a", "2012")
        page.click("#tl-next")
        page.click("#tab-btn-historical")
        expect(page.locator("#hist-year-label")).to_have_text("2023")
        expect(page.locator("#an-territory")).to_have_value("60701000")
        page.click("#tab-btn-landcover")
        expect(page.locator("#lc-class option").first).to_be_attached()
        page.click("#tab-btn-timeline")
        expect(page.locator("#tl-year-a")).to_have_value("2012")
        query = parse_qs(urlsplit(page.locator("#tl-top-studio").get_attribute("href")).query)
        assert query["year"] == ["2023"] and query["oktmo"] == ["60701000"]
        assert page.evaluate("window.originalDocument === document")
        for path in ("/api/analytics/geometry?region=rostov", "/api/analytics/historical?region=rostov"):
            assert sum(path in req for req in requests) == 1
        assert not errors
        browser.close()


@pytest.mark.skipif(not DATA_DIR or not BASE.startswith("http://127.0.0.1:"), reason="Isolated server required")
def test_academic_region_and_panel(monkeypatch):
    from playwright.sync_api import sync_playwright, expect
    import server

    users = _seed_users_and_sessions(monkeypatch)
    with sync_playwright() as pw:
        browser = _launch_browser(pw)
        page = browser.new_page(viewport={"width": 1024, "height": 600}, service_workers="block")
        page.context.add_cookies([dict(name=server.SESSION_COOKIE_NAME, value=users["student"][1], url=BASE)])
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/", wait_until="domcontentloaded")
        for region, count, oktmo in (("rostov", 55, "60701000"), ("krasnodar", 44, "03601000")):
            page.locator(f'.hero-tabs [data-region="{region}"]').click()
            expect(page.locator("#hero-territory option")).to_have_count(count, timeout=15000)
            page.select_option("#hero-territory", oktmo)
            expect(page.locator("#hero-passport")).to_have_attribute("href", f"/map/{region}?passport={oktmo}")
            expect(page.locator("#hero-summary")).to_contain_text("чел.")
            assert page.locator("#hero-map path.leaflet-interactive").count() >= count
        page.click("#hero-region-link")
        page.wait_for_url("**/map/krasnodar*")
        page.wait_for_selector("#region-picker", state="attached", timeout=25000)
        page.wait_for_selector("#map-loader", state="hidden", timeout=25000)
        page.evaluate("closeWelcomeModal()")
        expect(page.locator("#region-picker")).to_have_value("krasnodar")
        assert page.evaluate("document.getElementById('top-nav-panel').scrollWidth <= innerWidth")
        width = page.locator(".region-map").bounding_box()["width"]
        page.locator("#region-split").press("ArrowLeft")
        page.wait_for_function("w => getMapObject().getSize().x < w", arg=width)
        page.click("#region-panel")
        page.wait_for_function("getMapObject().getSize().x === innerWidth")
        page.click("#region-panel")
        expect(page.locator("#quiz-controls")).to_be_visible()
        page.goto(BASE + "/analytics?tab=statistics", wait_until="domcontentloaded")
        expect(page.locator("#an-rows tr")).to_have_count(55, timeout=15000)
        unit = page.locator("#an-unit").inner_text().split(", ", 1)[1]
        assert unit and unit not in page.locator("#an-rows tr:first-child td:last-child").inner_text()
        page.locator("#an-statistics .an-toggle").click()
        expect(page.locator("#hist-panel")).to_be_hidden()
        page.set_viewport_size({"width": 320, "height": 568})
        page.locator("#tab-btn-historical").click()
        expect(page.locator("#an-hist-ws-export-btn")).to_be_in_viewport()
        assert not errors
        browser.close()
