"""Opt-in browser QA checks for GeoAtlas 3.1.2 Unified Map Workspace."""

from io import BytesIO
import base64
import os
import zipfile

import geopandas as gpd
import pytest
from shapely.geometry import Polygon


BASE = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(not BASE, reason="Set GEOATLAS_BROWSER_URL for isolated browser checks")


def _launch_browser(playwright):
    return playwright.chromium.launch(
        channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"),
        headless=True,
    )


def _create_and_publish_user_map(tmp_path):
    import urllib.request
    import json

    shp = tmp_path / "ws_poly.shp"
    gpd.GeoDataFrame(
        {"CODE": ["01", "02"], "NAME": ["Берёзовый край", "Степной край"]},
        geometry=[
            Polygon([(39.0, 47.0), (39.2, 47.0), (39.2, 47.2), (39.0, 47.2)]),
            Polygon([(39.2, 47.0), (39.4, 47.0), (39.4, 47.2), (39.2, 47.2)]),
        ],
        crs="EPSG:4326",
    ).to_file(shp, encoding="utf-8")
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for part in tmp_path.glob("ws_poly.*"):
            zf.write(part, part.name)

    from playwright.sync_api import sync_playwright

    cred = base64.b64encode(b"admin:admin").decode()
    with sync_playwright() as p:
        req = p.request.new_context(
            base_url=BASE,
            extra_http_headers={"Authorization": f"Basic {cred}", "Sec-Fetch-Site": "same-origin"},
        )
        up = req.post(
            "/api/upload-map",
            multipart={
                "file": {"name": "ws_poly.zip", "mimeType": "application/zip", "buffer": buf.getvalue()},
                "region_name": "Тестовый полигон WS",
            },
        )
        assert up.status == 200, up.text()
        meta = up.json()
        slug, mid = meta["slug"], meta["id"]
        vbase = f"/api/admin/user-maps/{mid}/versions/1"
        cfg = req.patch(
            f"{vbase}/configure",
            data=json.dumps({
                "title": "Тестовый полигон WS",
                "name_field": "NAME",
                "id_field": "CODE",
                "source": "Тестовая фикстура",
                "license": "Тест",
                "source_date": "2026-01-01",
                "rights_confirmed": True,
                "legal_reviewed": True,
            }),
            headers={"Content-Type": "application/json"},
        )
        assert cfg.status == 200
        assert req.post(f"{vbase}/verify").status == 200
        assert req.post(f"{vbase}/publish").status == 200
        req.dispose()
        return slug


@pytest.mark.parametrize("width", [320, 390, 768, 1366, 1920, 2560])
def test_workspace_pages_responsive_and_zero_overflow(width):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    routes = ["/analytics", "/laboratory", "/maps3d", "/timeline", "/studio", "/remote-sensing", "/hydrology", "/practicum"]
    with sync_playwright() as p:
        browser = _launch_browser(p)
        page = browser.new_page(viewport={"width": width, "height": 900 if width >= 1024 else 844}, service_workers="block")
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        for route in routes:
            page.goto(BASE + route, wait_until="domcontentloaded")
            page.wait_for_timeout(450)
            overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, f"Horizontal overflow on {route} at width {width}"
        # Toggle dark mode and re-verify key routes have no overflow
        page.goto(BASE + "/analytics", wait_until="domcontentloaded")
        page.locator("#theme-toggle").click()
        assert page.locator("html").get_attribute("data-theme") in ("light", "dark")
        assert not page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
        assert not errors, errors
        browser.close()


def test_workspace_search_object_card_fullscreen_and_state(tmp_path):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    shot_dir = os.environ.get("GEOATLAS_WS_SCREENSHOT_DIR", "")
    slug = _create_and_publish_user_map(tmp_path)

    with sync_playwright() as p:
        browser = _launch_browser(p)

        # 1. Analytics: search, object card, cross-tool links, fullscreen + Escape, state persistence & URL override, mobile map-first
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE + "/analytics", wait_until="domcontentloaded")
        page.locator("#hist-map.leaflet-container").wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(400)
        search_input = page.locator("#an-hist-ws-search input.ga-ws-search-input")
        search_input.fill("вешен")
        page.locator("#an-hist-ws-search .ga-ws-search-item").first.wait_for(state="visible", timeout=5000)
        page.locator("#an-hist-ws-search .ga-ws-search-item").first.click()
        page.locator("#an-hist-object-card.ga-ws-card").wait_for(state="visible", timeout=5000)
        card_text = page.locator("#an-hist-object-card").inner_text()
        assert "Шолоховский" in card_text or "Вёшен" in card_text or "Вёшенская" in card_text
        assert page.locator("#an-hist-object-card a[href*='/laboratory']").count() == 1
        assert page.locator("#an-hist-object-card a[href*='/maps3d']").count() == 1

        # Fullscreen toggle + Escape
        page.locator("#hist-ws-fullscreen").click()
        assert page.locator("#hist-ws-stage.ga-ws-fullscreen-active").count() == 1
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
        assert page.locator("#hist-ws-stage.ga-ws-fullscreen-active").count() == 0

        # Non-PII state persistence + URL priority
        page.select_option("#hist-region", "krasnodar")
        page.wait_for_timeout(400)
        raw_ls = page.evaluate("() => localStorage.getItem('geoatlas_ws_v1:analytics')")
        assert raw_ls and "krasnodar" in raw_ls and "@" not in raw_ls
        page.goto(BASE + "/analytics?region=rostov", wait_until="domcontentloaded")
        page.locator("#hist-map.leaflet-container").wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(400)
        assert page.locator("#hist-region").input_value() == "rostov"
        page.locator("#hist-ws-reset-state").click()
        page.wait_for_timeout(300)
        assert page.evaluate("() => localStorage.getItem('geoatlas_ws_v1:analytics')") in (None, "") or '"region":"rostov"' in page.evaluate("() => localStorage.getItem('geoatlas_ws_v1:analytics') || ''")

        # Analytics mobile map-first check + optional screenshot
        mob = browser.new_page(viewport={"width": 390, "height": 844}, service_workers="block")
        mob.goto(BASE + "/analytics", wait_until="domcontentloaded")
        mob.locator("#hist-map.leaflet-container").wait_for(state="visible", timeout=15000)
        mob.wait_for_timeout(500)
        box = mob.locator("#hist-map").bounding_box()
        assert box is not None and box["y"] <= 380, f"Mobile Analytics map starts too low: y={box}"
        if shot_dir:
            mob.screenshot(path=os.path.join(shot_dir, "ws_after_analytics_390.png"))
        mob.close()

        # 2. Laboratory: search, hidden unavailable HydroSHEDS, export menu, mobile toolbar preservation, screenshot
        page.goto(BASE + "/laboratory", wait_until="domcontentloaded")
        page.locator("#lab-ws-search input.ga-ws-search-input").wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(600)
        # Check unavailable HydroSHEDS layer is hidden when catalog says unavailable
        if page.locator("#lab-layer-basins").count() > 0:
            row = page.locator("#lab-layer-basins").locator("xpath=ancestor::*[contains(@class,'lab-layer-row')][1]")
            is_avail = page.evaluate("""async () => {
                const r = await fetch('/api/hydrology/catalog'); const d = await r.json();
                return !!(d.regions?.rostov?.layers?.basins?.available);
            }""")
            if not is_avail:
                assert row.is_hidden()
        page.locator("#lab-ws-search input.ga-ws-search-input").fill("азов")
        page.locator("#lab-ws-search .ga-ws-search-item").first.wait_for(state="visible", timeout=5000)
        page.locator("#lab-ws-search .ga-ws-search-item").first.click()
        page.locator("#lab-object-card.ga-ws-card").wait_for(state="visible", timeout=5000)
        if shot_dir:
            page.screenshot(path=os.path.join(shot_dir, "ws_after_lab_1366.png"))

        # 3. Imported User Map: search 'берез' -> finds 'Берёзовый край', no fake analytics links
        auth_ctx = browser.new_context(
            viewport={"width": 1366, "height": 900},
            extra_http_headers={"Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()},
            service_workers="block",
        )
        um_page = auth_ctx.new_page()
        um_page.on("pageerror", lambda e: errors.append(str(e)))
        um_page.goto(BASE + f"/map/{slug}", wait_until="domcontentloaded")
        um_page.locator("#um-map.leaflet-container").wait_for(state="visible", timeout=15000)
        um_page.locator("#um-map .leaflet-interactive").first.wait_for(timeout=15000)
        um_page.locator("#um-ws-search input.ga-ws-search-input").fill("берез")
        um_page.locator("#um-ws-search .ga-ws-search-item").first.wait_for(state="visible", timeout=5000)
        um_page.locator("#um-ws-search .ga-ws-search-item").first.click()
        um_page.locator("#um-object-card.ga-ws-card").wait_for(state="visible", timeout=5000)
        assert "Берёзовый край" in um_page.locator("#um-object-card").inner_text()
        assert um_page.locator("#um-object-card a[href*='/analytics']").count() == 0
        if shot_dir:
            um_page.screenshot(path=os.path.join(shot_dir, "ws_after_usermap_1366.png"))
        um_page.close()

        # 4. 3D Maps & /topo + HydroSHEDS hiding + URL priority
        page.goto(BASE + "/maps3d", wait_until="domcontentloaded")
        page.locator("#m3d-ws-search input.ga-ws-search-input").wait_for(state="visible", timeout=15000)
        page.locator("#m3d-loading").wait_for(state="hidden", timeout=20000)
        page.wait_for_timeout(500)
        if shot_dir:
            page.screenshot(path=os.path.join(shot_dir, "ws_after_maps3d_1366.png"))
        page.goto(BASE + "/maps3d?view=topo", wait_until="domcontentloaded")
        page.locator("#m3d-view-topo").wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(400)
        assert page.locator("#m3d-view-topo").get_attribute("aria-pressed") == "true"

        # 5. Hydrology export menu must NEVER include GeoJSON
        page.goto(BASE + "/hydrology", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        page.locator("#hy-ws-export button").first.click()
        menu_txt = page.locator("#hy-ws-export").inner_text()
        assert "GeoJSON" not in menu_txt and "JSON" not in menu_txt

        # 6. Practicum: has fullscreen & extent reset, NO search input hint
        page.goto(BASE + "/practicum", wait_until="domcontentloaded")
        assert page.locator("#prac-ws-fullscreen").count() == 1
        assert page.locator("#prac-ws-bar input.ga-ws-search-input").count() == 0

        # Output summary table for metrics verification
        metrics = {}
        mob2 = auth_ctx.new_page()
        mob2.set_viewport_size({"width": 390, "height": 844})
        for key, url, sel in [
            ("analytics", "/analytics", "#hist-map"),
            ("lab", "/laboratory", "#lab-map"),
            ("usermap", f"/map/{slug}", "#um-map"),
            ("timeline", "/timeline", "#tl-map-a"),
            ("studio", "/studio", "#st-map"),
            ("rs", "/remote-sensing", "#rs-map-a"),
            ("hydro", "/hydrology", "#hy-map"),
            ("prac", "/practicum", "#prac-map"),
        ]:
            mob2.goto(BASE + url, wait_until="domcontentloaded")
            mob2.wait_for_timeout(350)
            mb = mob2.locator(sel).bounding_box()
            ov = mob2.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            metrics[key] = (round(mb["y"]) if mb else -1, ov)
        mob2.close()
        auth_ctx.close()
        print("AFTER_MOBILE_METRICS:", metrics)
        assert all(y <= 430 and not ov for y, ov in metrics.values()), metrics
        assert not errors, errors
        browser.close()
