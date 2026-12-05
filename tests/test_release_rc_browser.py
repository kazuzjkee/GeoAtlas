"""Opt-in Playwright full-platform visual acceptance suite for GeoAtlas 3.0 RC."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import tempfile
import time
import uuid

import pytest

BASE_URL = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
DATA_DIR = os.environ.get("GEOATLAS_RC_BROWSER_DATA_DIR", "")
pytestmark = pytest.mark.skipif(
    not BASE_URL.startswith(("http://127.0.0.1:", "http://localhost:")) or not DATA_DIR,
    reason="Set GEOATLAS_BROWSER_URL and GEOATLAS_RC_BROWSER_DATA_DIR to run RC visual acceptance",
)


def _check_overflow(page, label: str) -> None:
    ov = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert ov <= 2, f"Horizontal overflow {ov}px on {label}"


def test_rc_all_major_pages_responsive_themes_and_screenshots(tmp_path, monkeypatch):
    from playwright.sync_api import sync_playwright
    import auth_service
    import db
    import server

    data_dir = Path(DATA_DIR).resolve()
    assert data_dir.is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert data_dir.name != "geoatlas_data"
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    monkeypatch.setattr(auth_service, "_CACHED_PEPPER", None)
    db.init_db()

    art_dir = Path(os.environ.get("GEOATLAS_RC_ART_DIR") or tmp_path)
    art_dir.mkdir(parents=True, exist_ok=True)
    suffix = uuid.uuid4().hex[:10]
    with db._conn() as conn:
        now = time.time()
        cur = conn.execute(
            "INSERT INTO users(email, full_name, role, created_at, updated_at) VALUES (?,?,?,?,?)",
            (f"rc_admin_{suffix}@sfedu.test", "РК Администратор", "admin", now, now),
        )
        admin_id = int(cur.lastrowid)
        conn.commit()
    token = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token, "session"), admin_id)

    errors: list[str] = []
    public_pages = [
        ("/", "rc_home_1366.png", ".hero-section"),
        ("/auth", None, "#btn-login-submit"),
        ("/dictionary", None, "body"),
        ("/methodology", None, "body"),
        ("/analytics", "rc_analytics_1366.png", "body"),
        ("/maps3d", "rc_maps3d_1366.png", ".maplibregl-canvas"),
        ("/laboratory", "rc_laboratory_1366.png", "body"),
        ("/timeline", "rc_timeline_1366.png", "body"),
        ("/studio", "rc_studio_1366.png", "body"),
        ("/remote-sensing", "rc_remote_sensing_1366.png", "body"),
        ("/hydrology", "rc_hydrology_1366.png", "body"),
        ("/atlases", "rc_atlases_1366.png", ".at-atlas-card"),
        ("/practicum", None, "body"),
    ]
    authed_pages = [
        ("/map/rostov", None, "body"),
        ("/map/krasnodar", None, "body"),
        ("/education", "rc_education_1366.png", "#edu-teacher"),
        ("/admin", "rc_admin_1366.png", "body"),
    ]

    with sync_playwright() as p:
        browser = p.chromium.launch()
        pub_ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        pg = pub_ctx.new_page()
        pg.on("pageerror", lambda err: errors.append(f"PUB {pg.url}: {err}"))

        for route, shot, wait_sel in public_pages:
            pg.set_viewport_size({"width": 1366, "height": 900})
            pg.evaluate("document.documentElement.dataset.theme = 'light'")
            resp = pg.goto(f"{BASE_URL}{route}", wait_until="domcontentloaded", timeout=30000)
            assert resp is not None and resp.status == 200, f"{route} returned {resp.status if resp else None}"
            pg.locator(wait_sel).first.wait_for(state="visible", timeout=20000)
            if route == "/maps3d":
                pg.wait_for_function("() => !document.getElementById('loading-overlay') || getComputedStyle(document.getElementById('loading-overlay')).display === 'none'", timeout=20000)
            pg.wait_for_timeout(450)
            if route == "/hydrology":
                # Without GEOATLAS_HYDROLOGY_ENABLED=1, hydrology gracefully reports unavailability without crashing
                body_text = pg.inner_text("body")
                assert len(body_text.strip()) > 30
            if shot:
                pg.screenshot(path=str(art_dir / shot))
            _check_overflow(pg, f"{route} light 1366")

            pg.evaluate("document.documentElement.dataset.theme = 'dark'")
            pg.wait_for_timeout(150)
            _check_overflow(pg, f"{route} dark 1366")

            pg.set_viewport_size({"width": 390, "height": 844})
            pg.wait_for_timeout(180)
            _check_overflow(pg, f"{route} dark 390")
            if route == "/atlases":
                pg.evaluate("document.documentElement.dataset.theme = 'light'; window.scrollTo(0, 0);")
                pg.wait_for_timeout(120)
                pg.screenshot(path=str(art_dir / "rc_mobile_390.png"))

        pub_ctx.close()

        adm_ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        adm_ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": token, "url": BASE_URL}])
        apg = adm_ctx.new_page()
        apg.on("pageerror", lambda err: errors.append(f"ADM {apg.url}: {err}"))

        for route, shot, wait_sel in authed_pages:
            apg.set_viewport_size({"width": 1366, "height": 900})
            apg.evaluate("document.documentElement.dataset.theme = 'light'")
            resp = apg.goto(f"{BASE_URL}{route}", wait_until="domcontentloaded", timeout=30000)
            assert resp is not None and resp.status == 200, f"{route} returned {resp.status if resp else None}"
            apg.locator(wait_sel).first.wait_for(state="visible", timeout=20000)
            apg.wait_for_timeout(450)
            if shot:
                apg.screenshot(path=str(art_dir / shot))
            _check_overflow(apg, f"{route} 1366")
            if not route.startswith("/map/"):
                apg.set_viewport_size({"width": 390, "height": 844})
                apg.wait_for_timeout(180)
                _check_overflow(apg, f"{route} 390")

        adm_ctx.close()
        browser.close()

    assert not errors, f"Browser page errors: {errors}"
