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
    import legal_store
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
        adm_cur = conn.execute(
            "INSERT INTO users(email, full_name, role, email_verified, created_at, updated_at) VALUES (?,?,?,1,?,?)",
            (f"admin_{suffix}@geoatlas.local", "Администратор ПДн", "admin", now, now),
        )
        adm_uid = int(adm_cur.lastrowid)
        conn.commit()
    tok = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(tok, "session"), uid)
    adm_tok = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(adm_tok, "session"), adm_uid)
    rep = legal_store.create_content_report(
        uid,
        target_type="atlas",
        target_id=f"atlas-test-{suffix}",
        reason="Проверка модерации в Admin UI",
        details="Тестовая жалоба 149-ФЗ",
    )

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

        # 2. Register form shows 2 separate unchecked required checkboxes, version/sha256 meta & synthetic notice
        pg.set_viewport_size({"width": 1366, "height": 900})
        pg.evaluate("document.documentElement.dataset.theme = 'light'")
        pg.goto(f"{BASE_URL}/register", wait_until="domcontentloaded", timeout=30000)
        pg.locator("#reg-terms").wait_for(state="visible", timeout=15000)
        pg.wait_for_function("() => document.getElementById('reg-consent-meta').textContent.includes('SHA-256')", timeout=15000)
        assert not pg.is_checked("#reg-terms")
        assert not pg.is_checked("#reg-consent")
        assert not pg.is_checked("#reg-notify")
        pg.screenshot(path=str(art_dir / "rc2_register_1366.png"))
        anon.close()

        # 3. Privacy cabinet authenticated workflow + deadline rendering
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
        cpg.wait_for_function("() => document.getElementById('pr-requests-list').textContent.includes('10 раб. дн.')", timeout=15000)
        cpg.screenshot(path=str(art_dir / "rc2_privacy_cabinet_1366.png"))
        cpg.set_viewport_size({"width": 390, "height": 844})
        cpg.wait_for_timeout(150)
        _check_overflow(cpg, "/account/privacy 390")
        cpg.screenshot(path=str(art_dir / "rc2_privacy_mobile_390.png"))
        ctx.close()

        # 4. Admin panel UI workflow for privacy_requests (with 152-FZ deadlines) and content_reports
        actx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        actx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": adm_tok, "url": BASE_URL}])
        apg = actx.new_page()
        apg.on("pageerror", lambda err: errors.append(f"ADM {apg.url}: {err}"))
        apg.goto(f"{BASE_URL}/admin", wait_until="domcontentloaded", timeout=30000)
        tab_btn = apg.locator("button[data-tab='tab-legal-compliance']")
        tab_btn.wait_for(state="visible", timeout=15000)
        tab_btn.click()
        apg.wait_for_function("() => document.getElementById('lc-privacy-requests-body').textContent.includes('access_info')", timeout=15000)
        apg.wait_for_function(f"() => document.getElementById('lc-content-reports-body').textContent.includes('{rep['id']}')", timeout=15000)
        first_pr_row = apg.locator("#lc-privacy-requests-body tr").first
        first_pr_row.locator("select[data-role='pr-status']").select_option("resolved")
        first_pr_row.locator("input[data-role='pr-note']").fill("Справка предоставлена в кабинете")
        first_pr_row.locator("button").click()
        apg.wait_for_function("() => document.getElementById('lc-privacy-requests-body').textContent.includes('resolved')", timeout=15000)
        rep_row = apg.locator(f"#lc-content-reports-body tr[data-report-id='{rep['id']}']")
        rep_row.locator("input[data-role='rep-note']").fill("Ограничено в рамках теста")
        rep_row.locator("button[data-action='restrict']").click()
        apg.wait_for_function(f"() => document.getElementById('lc-content-reports-body').textContent.includes('resolved_restricted')", timeout=15000)
        apg.screenshot(path=str(art_dir / "rc2_admin_legal_1366.png"))
        actx.close()
        browser.close()

    assert not errors, f"Browser pageerrors: {errors}"
