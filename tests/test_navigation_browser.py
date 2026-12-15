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
        browser = playwright.chromium.launch(headless=True, **({"channel": os.environ["GEOATLAS_BROWSER_CHANNEL"]} if os.environ.get("GEOATLAS_BROWSER_CHANNEL") else {}))
        page = browser.new_page(viewport={"width": width, "height": 800}, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        for route in ("/", "/analytics", "/maps3d", "/dictionary", "/practicum"):
            page.goto(BASE + route, wait_until="domcontentloaded")
            nav = page.locator("header.top-navbar")
            assert nav.count() == 1
            assert page.locator('head link[href="/favicon.ico"]').count() == 1
            assert page.locator('head link[rel="apple-touch-icon"][sizes="180x180"]').count() == 1
            assert nav.locator(".brand-logo-wrap").get_attribute("href") == "https://sfedu.ru/"
            assert abs(nav.bounding_box()["height"] - 65) <= 1
            if width <= 1024 or route in ("/", "/analytics"):
                assert nav.locator("a[aria-current='page']:visible").count() == (0 if width <= 1024 else 1)
            else:
                assert nav.locator("#ga-more-btn.active").count() == 1
            assert nav.locator(".ga-role-admin:visible").count() == 0
            assert nav.evaluate("element => element.scrollWidth <= innerWidth")
            if width <= 1024:
                assert nav.locator("#ga-mobile-toggle").is_visible()
                nav.locator("#ga-mobile-toggle").click()
                assert nav.locator("#ga-mobile-drawer").is_visible()
                assert nav.locator("#ga-mobile-drawer a[aria-current='page']:visible").count() == 1
                page.keyboard.press("Escape")
                assert nav.locator("#ga-mobile-drawer").is_hidden()
            else:
                assert nav.locator("#ga-mobile-toggle").is_hidden()
                nav.locator("#ga-more-btn").click()
                if route not in ("/", "/analytics"):
                    assert nav.locator("#ga-more-menu a[aria-current='page']:visible").count() == 1
                urls = nav.locator(".nav-center-block a:visible").evaluate_all("links => links.map(a => a.href)")
                assert len(urls) == len(set(urls))
                assert nav.locator(".nav-center-block a[href='/education']").is_visible()
                assert nav.locator("#ga-more-menu .nav-tool-group").count() == 4
                for category in ("Картография", "Исследования", "Образование", "Справочные материалы"):
                    assert nav.locator("#ga-more-menu .nav-more-group-title", has_text=category).count() == 1
                page.keyboard.press("Escape")
                assert nav.locator("#ga-more-menu").is_hidden()
            assert not errors, (route, errors)
        page.locator("#theme-toggle").click()
        assert page.locator("html").get_attribute("data-theme") in ("light", "dark")
        browser.close()


@pytest.mark.parametrize("width", [320, 390, 768])
def test_mobile_lab_toolbar_preserves_map_space(width):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": os.environ["GEOATLAS_BROWSER_CHANNEL"]} if os.environ.get("GEOATLAS_BROWSER_CHANNEL") else {}))
        page = browser.new_page(viewport={"width": width, "height": 800}, service_workers="block")
        page.goto(BASE + "/laboratory", wait_until="domcontentloaded")
        toolbar = page.locator(".lab-toolbar")
        assert toolbar.bounding_box()["height"] <= 60
        assert toolbar.evaluate("element => element.scrollWidth > element.clientWidth")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()


def test_education_guest_has_direct_sign_in():
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": os.environ["GEOATLAS_BROWSER_CHANNEL"]} if os.environ.get("GEOATLAS_BROWSER_CHANNEL") else {}))
        page = browser.new_page(viewport={"width": 390, "height": 800}, service_workers="block")
        page.goto(BASE + "/education", wait_until="domcontentloaded")
        sign_in = page.locator("#edu-signin")
        sign_in.wait_for(state="visible")
        assert sign_in.get_by_role("link", name="Войти в аккаунт").get_attribute("href") == "/login"
        assert page.locator("#edu-status").inner_text() == ""
        browser.close()


def test_region_follows_navigation_between_map_modules():
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": os.environ["GEOATLAS_BROWSER_CHANNEL"]} if os.environ.get("GEOATLAS_BROWSER_CHANNEL") else {}))
        page = browser.new_page(viewport={"width": 1366, "height": 800}, service_workers="block")
        page.goto(BASE + "/timeline?region=krasnodar", wait_until="domcontentloaded")
        page.locator("#tl-region").wait_for(state="visible")
        page.locator("#ga-more-btn").click()
        page.locator("#ga-more-menu a[href='/studio']").click()
        page.wait_for_url("**/studio?region=krasnodar")
        assert page.locator("#st-region").input_value() == "krasnodar"
        page.goto(BASE + "/laboratory?region=krasnodar", wait_until="domcontentloaded")
        page.wait_for_function("document.querySelector('#lab-region').value === 'krasnodar'")
        page.goto(BASE + "/hydrology?region=krasnodar", wait_until="domcontentloaded")
        assert page.locator("#hy-region").input_value() == "krasnodar"
        browser.close()


def test_3d_map_is_reachable_from_shared_menu():
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": os.environ["GEOATLAS_BROWSER_CHANNEL"]} if os.environ.get("GEOATLAS_BROWSER_CHANNEL") else {}))
        page = browser.new_page(viewport={"width": 1366, "height": 800}, service_workers="block")
        page.goto(BASE + "/dictionary", wait_until="domcontentloaded")
        page.locator("#ga-more-btn").click()
        page.locator("#ga-more-menu a[href='/maps3d']").click()
        page.wait_for_url("**/maps3d")
        assert page.locator("#m3d-map").count() == 1
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(BASE + "/dictionary", wait_until="domcontentloaded")
        page.locator("#ga-mobile-toggle").click()
        mobile = page.locator("#ga-mobile-drawer a[href='/maps3d']")
        assert mobile.count() == 1 and mobile.is_visible()
        mobile.click()
        page.wait_for_url("**/maps3d")
        assert page.locator("#m3d-map").count() == 1
        browser.close()


@pytest.mark.parametrize("role,visible", [("student", False), ("teacher", True), ("admin", True)])
def test_header_admin_entry_follows_authenticated_role(role, visible):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": os.environ["GEOATLAS_BROWSER_CHANNEL"]} if os.environ.get("GEOATLAS_BROWSER_CHANNEL") else {}))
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
