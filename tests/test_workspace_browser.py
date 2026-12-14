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
