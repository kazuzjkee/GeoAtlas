"""Opt-in admin acceptance against an isolated local server and disposable SQLite."""
import base64
import os
from pathlib import Path

import pytest

BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE.startswith(("http://127.0.0.1:", "http://localhost:")),
                                reason="Set GEOATLAS_BROWSER_URL for an isolated test server")


def test_admin_sections_and_real_actions(tmp_path):
    from playwright.sync_api import sync_playwright

    out = Path(os.environ.get("GEOATLAS_ADMIN_ART_DIR") or tmp_path)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        context = browser.new_context(viewport={"width": 1366, "height": 900},
            extra_http_headers={"Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()},
            service_workers="block")
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/admin", wait_until="domcontentloaded")
        sections = ["tab-home-overview", "tab-user-analytics", "tab-login-analytics", "tab-usage-maps",
                    "tab-monitoring", "tab-data-quality", "tab-backups", "tab-testing", "tab-overview",
                    "tab-maps", "tab-audit-log"]
        for theme in ("light", "dark"):
            page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
            for section in sections:
                page.evaluate("tab => switchAdminTab(tab)", section)
                assert page.locator("#" + section).is_visible(), section
                if theme == "light":
                    if section == "tab-data-quality":
                        page.wait_for_function("!document.querySelector('#dq-table-body')?.textContent.includes('Проверка наборов данных')", timeout=20000)
                    page.wait_for_timeout(180)
                    page.screenshot(path=str(out / f"admin-{section}.png"), full_page=True)
            for width in (390, 768, 1366, 1920, 2560):
                page.set_viewport_size({"width": width, "height": 900})
                for section in ("tab-user-analytics", "tab-testing", "tab-maps", "tab-data-quality", "tab-audit-log"):
                    page.evaluate("tab => switchAdminTab(tab)", section)
                    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 3, (theme, width, section)
        page.evaluate("switchAdminTab('tab-overview')")
        assert page.locator("#exec-metric-depts").count() == 0
        assert "ФГОС" not in page.locator("#executive-dashboard-section").inner_text()
        assert page.locator("#exec-metric-teachers").inner_text() == "0"  # only development fixtures
        assert page.locator("#exec-metric-avg-score").inner_text() == "Нет данных"
        page.set_viewport_size({"width": 1366, "height": 900})
        page.evaluate("switchAdminTab('tab-backups')")
        page.locator("#backup-create-btn").click()
        page.get_by_text("SHA-256 SQLite:").wait_for(timeout=20000)
        page.evaluate("switchAdminTab('tab-audit-log')")
        page.locator("#al-days-select").select_option("all")
        page.locator("#al-table-body tr").first.wait_for()
        assert not errors, errors
        browser.close()


def test_folium_map_open_and_user_layer_change_increment_analytics():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        context = browser.new_context(viewport={"width": 1366, "height": 900},
            extra_http_headers={"Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()},
            service_workers="block")
        page = context.new_page()
        usage = lambda: context.request.get(BASE + "/api/admin/usage-analytics?days=all").json()["maps"]
        before = usage()
        page.goto(BASE + "/public/maps/rostov_quiz_map.html", wait_until="load")
        page.wait_for_function("window.currentRegionKey === 'rostov'")
        assert page.evaluate("window._geoatlasTelemetryReady === true")
        page.wait_for_timeout(500)
        if page.locator("#welcome-modal").is_visible():
            page.locator("#welcome-modal .btn-start").click()
            page.locator("#welcome-modal").wait_for(state="hidden")
        page.wait_for_timeout(300)
        controls = page.locator(".leaflet-control-layers-overlays label input")
        assert controls.count() >= 2
        choice = page.locator(".leaflet-control-layers-overlays label:has(input:checked)").first
        choice.click()
        page.wait_for_function("() => true")
        page.wait_for_timeout(350)
        after = usage()
        assert after["total_map_opens"] >= before["total_map_opens"] + 1
        assert after["total_layer_toggles"] >= before["total_layer_toggles"] + 1, page.evaluate("({map:!!window._leaflet_map,layerControls:window._geoatlasLayerControls?.length,ready:window._geoatlasTelemetryReady})")
        page.goto(BASE + "/public/maps/rostov_quiz_map.html?passport=60701000", wait_until="load")
        page.wait_for_timeout(1500)
        assert usage()["total_passport_opens"] >= before["total_passport_opens"] + 1
        browser.close()
