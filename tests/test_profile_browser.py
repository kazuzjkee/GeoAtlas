"""Opt-in acceptance on the same isolated stand as the UX32 checks."""
import os
import pytest
from tests.test_ux_32_browser import BASE, _launch_browser, _seed_users_and_sessions

pytestmark = pytest.mark.skipif(not (BASE and os.getenv("GEOATLAS_UX32_DATA_DIR")), reason="Needs isolated UX server")


def test_personal_workspace_navigation_and_history(monkeypatch):
    from playwright.sync_api import sync_playwright, expect
    import db
    import server
    from tests.test_personal_workspace import attempts

    users = _seed_users_and_sessions(monkeypatch)
    uid, token, _ = users["student"]
    errors = []
    with sync_playwright() as pw:
        browser = _launch_browser(pw)
        page = browser.new_page(viewport={"width": 1366, "height": 768}, service_workers="block")
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(BASE + "/profile")
        assert page.url.startswith(BASE + "/login?")
        page.context.add_cookies([dict(name=server.SESSION_COOKIE_NAME, value=token, url=BASE)])
        page.goto(BASE + "/")
        page.click("#student-profile-badge")
        page.click("#ga-user-menu a[href='/profile']")
        expect(page.locator("#pw-user")).to_contain_text("Студент UX32")
        expect(page.locator("#pw-body")).to_contain_text("Начать практикум")
        page.evaluate("localStorage.setItem('geoatlas_achievements', JSON.stringify({duel_master:true}))")
        page.click("#pw-sections a[href='#achievements']")
        expect(page.locator(".earned")).to_have_count(0)
        expect(page.locator("#pw-body")).to_contain_text("без привязки")
        attempts(uid)
        db.create_lab_project(uid, "Личный проект", "", "rostov", {"layers":[]})
        page.goto(BASE + "/?open_profile=1")
        expect(page).to_have_url(BASE + "/profile")
        expect(page.locator(".pw-metrics dd").first).to_have_text("5")
        expect(page.locator(".pw-plot button")).to_have_count(1)
        for width, height, theme in [(1366,768,"light"), (390,844,"dark"), (320,568,"light")]:
            page.set_viewport_size(dict(width=width,height=height))
            page.evaluate("t=>applyGeoAtlasTheme(t)",theme)
            expect(page.locator("html")).to_have_attribute("data-theme",theme)
            page.click("#student-profile-badge")
            page.click("#ga-user-menu a[href='/profile#achievements']")
            page.get_by_role("button", name="Полученные", exact=True).click()
            expect(page.locator(".pw-award")).to_have_count(2)
            expect(page.locator(".pw-award.earned")).to_have_count(2)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.click("#pw-sections a[href='#education']")
            expect(page.locator("#pw-body")).to_contain_text("Запросите у преподавателя")
        page.click("#student-profile-badge")
        page.click("#ga-user-menu a[href='/profile#projects']")
        page.fill("#pw-body input", "нет такого проекта")
        expect(page.locator("#pw-body")).to_contain_text("Совпадений нет")
        page.fill("#pw-body input", "Личный")
        page.locator("#pw-body a.pw-row").click()
        page.wait_for_url("**/laboratory?project=*")
        page.goto(BASE + "/profile#settings")
        page.click("#pw-body .ga-btn-danger")
        page.wait_for_url(BASE + "/")
        assert page.evaluate("!!localStorage.getItem('geoatlas_achievements')")
        page.goto(BASE + "/profile")
        assert page.url.startswith(BASE + "/login?")
        assert not errors, errors
        browser.close()
