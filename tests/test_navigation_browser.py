"""Opt-in checks for the shared navigation rendered in a browser."""

import os

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL for isolated browser checks")


@pytest.mark.parametrize("width", [320, 390, 768, 1366, 1920])
def test_shared_header_layout_and_controls(width):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        page = browser.new_page(viewport={"width": width, "height": 800}, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        for route in ("/", "/analytics", "/maps3d", "/dictionary", "/practicum"):
            page.goto(BASE + route, wait_until="domcontentloaded")
            nav = page.locator("header.top-navbar")
            assert nav.count() == 1
            assert nav.locator(".brand-logo-wrap").get_attribute("href") == "https://sfedu.ru/"
            assert abs(nav.bounding_box()["height"] - 65) <= 1
            assert nav.locator("a[aria-current='page']").count() == 2  # desktop and mobile links
            assert nav.locator(".ga-role-admin:visible").count() == 0
            assert nav.evaluate("element => element.scrollWidth <= innerWidth")
            if width <= 1024:
                assert nav.locator("#ga-mobile-toggle").is_visible()
                nav.locator("#ga-mobile-toggle").click()
                assert nav.locator("#ga-mobile-drawer").is_visible()
                page.keyboard.press("Escape")
                assert nav.locator("#ga-mobile-drawer").is_hidden()
            else:
                assert nav.locator("#ga-mobile-toggle").is_hidden()
            assert not errors, (route, errors)
        page.locator("#theme-toggle").click()
        assert page.locator("html").get_attribute("data-theme") in ("light", "dark")
        browser.close()


@pytest.mark.parametrize("role,visible", [("student", False), ("teacher", True), ("admin", True)])
def test_header_admin_entry_follows_authenticated_role(role, visible):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 800}, service_workers="block")
        page.route("**/api/auth/me", lambda route: route.fulfill(status=200, json={
            "authenticated": True, "user": {"name": "Тестовый пользователь", "role": role, "group": "Тест"},
        }))
        page.goto(BASE + "/dictionary", wait_until="domcontentloaded")
        page.wait_for_function("document.querySelector('.top-navbar').dataset.authenticated === 'true'")
        assert page.locator(".ga-role-admin:visible").count() == (1 if visible else 0)
        assert page.locator("#auth-top-btn").is_hidden()
        assert page.locator("#student-profile-badge").is_visible()
        browser.close()
