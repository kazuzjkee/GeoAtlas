"""Opt-in Playwright browser acceptance tests for GeoAtlas 3.0.0-rc2 Legal Compliance."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import tempfile
import time
import uuid

import pytest

BASE_URL = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
DATA_DIR = os.environ.get("GEOATLAS_LEGAL_BROWSER_DATA_DIR", "")
pytestmark = pytest.mark.skipif(
    not BASE_URL.startswith(("http://127.0.0.1:", "http://localhost:")) or not DATA_DIR,
    reason="Set GEOATLAS_BROWSER_URL and GEOATLAS_LEGAL_BROWSER_DATA_DIR to run legal browser QA",
)


def _check_overflow(page, label: str) -> None:
    ov = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert ov <= 2, f"Overflow {ov}px on {label}"


def test_legal_pages_register_checkboxes_and_privacy_cabinet(tmp_path, monkeypatch):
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

    art_dir = Path(os.environ.get("GEOATLAS_LEGAL_ART_DIR") or tmp_path)
    art_dir.mkdir(parents=True, exist_ok=True)
    suffix = uuid.uuid4().hex[:10]
    with db._conn() as conn:
        now = time.time()
        cur = conn.execute(
            "INSERT INTO users(email, full_name, role, email_verified, created_at, updated_at) VALUES (?,?,?,1,?,?)",
            (f"legal_u_{suffix}@sfedu.test", "Пользователь ПДн", "student", now, now),
        )
        uid = int(cur.lastrowid)
        conn.commit()
    tok = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(tok, "session"), uid)

    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()

        # 1. All 6 public legal routes accessible before login, light/dark, 390/1366
        anon = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        pg = anon.new_page()
        pg.on("pageerror", lambda err: errors.append(f"ANON {pg.url}: {err}"))
        for route in ("/privacy", "/terms", "/consent", "/cookies", "/licenses", "/legal"):
            pg.set_viewport_size({"width": 1366, "height": 900})
            pg.evaluate("document.documentElement.dataset.theme = 'light'")
            r = pg.goto(f"{BASE_URL}{route}", wait_until="domcontentloaded", timeout=30000)
            assert r is not None and r.status == 200
            pg.wait_for_function("() => document.getElementById('lg-status-banner').textContent.includes('ЧЕРНОВИК')", timeout=15000)
            _check_overflow(pg, f"{route} 1366")
            if route == "/privacy":
                pg.screenshot(path=str(art_dir / "rc2_legal_1366.png"))
            pg.evaluate("document.documentElement.dataset.theme = 'dark'")
            pg.wait_for_timeout(120)
            pg.set_viewport_size({"width": 390, "height": 844})
            pg.wait_for_timeout(120)
            _check_overflow(pg, f"{route} dark 390")

        # 2. Register form shows 2 separate unchecked required checkboxes + 1 optional unchecked checkbox
        pg.set_viewport_size({"width": 1366, "height": 900})
        pg.evaluate("document.documentElement.dataset.theme = 'light'")
        pg.goto(f"{BASE_URL}/register", wait_until="domcontentloaded", timeout=30000)
        pg.locator("#reg-terms").wait_for(state="visible", timeout=15000)
        assert not pg.is_checked("#reg-terms")
        assert not pg.is_checked("#reg-consent")
        assert not pg.is_checked("#reg-notify")
        pg.screenshot(path=str(art_dir / "rc2_register_1366.png"))
        anon.close()

        # 3. Privacy cabinet authenticated workflow
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": tok, "url": BASE_URL}])
        cpg = ctx.new_page()
        cpg.on("pageerror", lambda err: errors.append(f"PRIV {cpg.url}: {err}"))
        cpg.goto(f"{BASE_URL}/account/privacy", wait_until="domcontentloaded", timeout=30000)
        cpg.locator("#pr-content").wait_for(state="visible", timeout=15000)
        cpg.wait_for_function("() => !document.getElementById('pr-consent-transition').hidden", timeout=15000)
        cpg.click("#pr-grant-consent")
        cpg.wait_for_function("() => document.getElementById('pr-consents-list').textContent.includes('personal_data_processing')", timeout=15000)
        cpg.fill("#pr-name", "Проверенный Студент")
        cpg.click("#pr-profile-form button[type='submit']")
        cpg.wait_for_function("() => document.getElementById('pr-status').textContent.includes('обновлены')", timeout=15000)
        cpg.select_option("#pr-req-type", "access_info")
        cpg.click("#pr-request-form button[type='submit']")
        cpg.wait_for_function("() => document.getElementById('pr-requests-list').textContent.includes('access_info')", timeout=15000)
        cpg.screenshot(path=str(art_dir / "rc2_privacy_cabinet_1366.png"))
        cpg.set_viewport_size({"width": 390, "height": 844})
        cpg.wait_for_timeout(150)
        _check_overflow(cpg, "/account/privacy 390")
        cpg.screenshot(path=str(art_dir / "rc2_privacy_mobile_390.png"))
        ctx.close()
        browser.close()

    assert not errors, f"Browser pageerrors: {errors}"
