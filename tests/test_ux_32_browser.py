"""Opt-in browser regression suite for GeoAtlas 3.2 UX & exploratory bug fixes."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import tempfile
import time
import uuid

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
DATA_DIR = (
    os.environ.get("GEOATLAS_UX32_DATA_DIR")
    or os.environ.get("GEOATLAS_DATA_DIR")
    or ""
)
pytestmark = pytest.mark.skipif(
    not BASE.startswith(("http://127.0.0.1:", "http://localhost:")) or not DATA_DIR,
    reason="Set GEOATLAS_BROWSER_URL and GEOATLAS_UX32_DATA_DIR (or GEOATLAS_DATA_DIR) for isolated UX 3.2 browser tests",
)


def _launch_browser(playwright):
    channel = os.environ.get("GEOATLAS_BROWSER_CHANNEL")
    kwargs = {"headless": True, "args": ["--enable-unsafe-swiftshader"]}
    if channel:
        kwargs["channel"] = channel
    return playwright.chromium.launch(**kwargs)


def _seed_users_and_sessions(monkeypatch) -> dict[str, tuple[int, str, str]]:
    import auth_service
    import db

    data_dir = Path(DATA_DIR).resolve()
    assert data_dir.is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert data_dir.name != "geoatlas_data"
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    monkeypatch.setattr(auth_service, "_CACHED_PEPPER", None)
    db.init_db()

    suffix = uuid.uuid4().hex[:8]
    seeded: dict[str, tuple[int, str, str]] = {}
    with db._conn() as conn:
        now = time.time()
        for role, name in (
            ("student", f"Студент UX32 {suffix}"),
            ("teacher", f"Преподаватель UX32 {suffix}"),
            ("admin", f"Администратор UX32 {suffix}"),
        ):
            email = f"ux32_{role}_{suffix}@sfedu.ru"
            cur = conn.execute(
                "INSERT INTO users(email, full_name, role, created_at, updated_at) VALUES (?,?,?,?,?)",
                (email, name, role, now, now),
            )
            seeded[role] = (int(cur.lastrowid), secrets.token_urlsafe(32), email)
        conn.commit()

    for uid, tok, _ in seeded.values():
        db.create_user_session(auth_service.hash_token(tok, "session"), uid)
    return seeded


def _attach_watchers(page, errors: list[str], bad_statuses: list[tuple[int, str]], label: str) -> None:
    page.on("pageerror", lambda err: errors.append(f"[{label}] pageerror: {err}"))

    def _on_resp(resp):
        if resp.status >= 500 and "/tiles/" not in resp.url:
            bad_statuses.append((resp.status, resp.url))

    page.on("response", _on_resp)


def test_ux32_auth_student_and_quiz_map(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    _, student_tok, _ = seeded["student"]
    errors: list[str] = []
    bad_statuses: list[tuple[int, str]] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": student_tok, "url": BASE}])
        page = ctx.new_page()
        _attach_watchers(page, errors, bad_statuses, "student-home")

        page.goto(f"{BASE}/", wait_until="domcontentloaded")
        page.locator("#student-profile-badge").wait_for(state="visible", timeout=15000)
        assert page.locator("#auth-top-btn").is_hidden()
        assert page.locator(".ga-role-admin:visible").count() == 0

        # Open profile modal & close via Escape
        page.click("#student-profile-badge")
        page.locator("#student-dashboard-modal").wait_for(state="visible", timeout=10000)
        page.keyboard.press("Escape")
        page.locator("#student-dashboard-modal").wait_for(state="hidden", timeout=5000)

        # Open authenticated student session on regional map /rostov_quiz_map.html before revoking session
        q_ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        q_ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": student_tok, "url": BASE}])
        q_page = q_ctx.new_page()
        _attach_watchers(q_page, errors, bad_statuses, "student-quiz")
        q_page.goto(f"{BASE}/rostov_quiz_map.html", wait_until="load")
        q_page.wait_for_function("() => typeof window.showHint === 'function'", timeout=25000)
        assert len(q_page.title().strip()) > 0
        assert q_page.locator(".admin-btn:visible").count() == 0

        # Verify hint typo fix (hc vs ht) makes #hint-container visible
        q_page.evaluate("""() => {
            isExamMode = false;
            quizData = [{ name: 'Азов', hint: 'Тестовая подсказка' }];
            currentQuestion = 0;
            const hc = document.getElementById('hint-container');
            if (hc) hc.style.display = 'none';
            window.showHint();
        }""")
        assert q_page.locator("#hint-container").evaluate("el => getComputedStyle(el).display !== 'none'")
        q_ctx.close()

        # Logout resets header & reveals #auth-top-btn cleanly
        page.evaluate("window.logoutStudent()")
        page.locator("#auth-top-btn").wait_for(state="visible", timeout=10000)
        assert page.locator("#ga-notification-count:visible").count() == 0
        page.reload(wait_until="domcontentloaded")
        page.locator("#auth-top-btn").wait_for(state="visible", timeout=10000)
        ctx.close()
        browser.close()

    assert not bad_statuses, f"5xx responses: {bad_statuses}"
    assert not [e for e in errors if "favicon" not in e.lower()], errors


def test_ux32_teacher_profile_atlases_education(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    _, teacher_tok, _ = seeded["teacher"]
    dash_statuses: list[int] = []
    assign_statuses: list[int] = []
    errors: list[str] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": teacher_tok, "url": BASE}])
        page = ctx.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("response", lambda r: dash_statuses.append(r.status) if "/api/student/dashboard" in r.url else None)
        page.on("response", lambda r: assign_statuses.append(r.status) if "/assignments" in r.url and "/api/education/" in r.url else None)

        # Home navbar & teacher profile modal
        page.goto(f"{BASE}/", wait_until="domcontentloaded")
        admin_link = page.locator("header .ga-role-admin").first
        admin_link.wait_for(state="visible", timeout=15000)
        assert admin_link.get_attribute("href") == "/education"

        page.click("#student-profile-badge")
        page.locator("#student-dashboard-modal").wait_for(state="visible", timeout=10000)
        modal_text = page.locator("#student-dashboard-modal").inner_text()
        assert "92%" not in modal_text
        assert "Преподаватель UX32" in modal_text
        assert not dash_statuses, f"Teacher profile must not call /api/student/dashboard, got {dash_statuses}"
        page.keyboard.press("Escape")

        # Create two groups on /education, verify invite banner clears when switching groups
        page.goto(f"{BASE}/education", wait_until="domcontentloaded")
        page.locator("#edu-teacher").wait_for(state="visible", timeout=15000)
        for idx in ("А", "Б"):
            page.fill("#edu-group-name", f"UX32-ГР-{idx}")
            page.fill("#edu-group-discipline", "Геоинформатика")
            page.click("#edu-group-form button")
            page.wait_for_function(f"() => document.getElementById('edu-teacher-groups')?.textContent.includes('UX32-ГР-{idx}')", timeout=10000)

        page.locator("#edu-teacher-groups button", has_text="Открыть").first.click()
        page.locator("#edu-invite-create").wait_for(state="visible", timeout=10000)
        page.click("#edu-invite-create")
        page.locator("#edu-invite-token").wait_for(state="visible", timeout=10000)
        assert len(page.locator("#edu-invite-token").inner_text().strip()) > 3

        # Select the other group ("Открыть") and confirm previous invite banner disappears
        page.locator("#edu-teacher-groups button", has_text="Открыть").first.click()
        page.wait_for_timeout(300)
        assert page.locator("#edu-invite-token").is_hidden()

        # Verify /atlases assignment dropdown fetches group tasks without 405
        page.goto(f"{BASE}/atlases", wait_until="domcontentloaded")
        page.locator(".at-atlas-card button").first.click()
        page.locator("#at-open-assign-btn").wait_for(state="visible", timeout=15000)
        page.click("#at-open-assign-btn")
        page.locator("#at-assign-panel").wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(400)
        assert 405 not in assign_statuses, f"HTTP 405 occurred in atlases assignment fetch: {assign_statuses}"
        assert all(s == 200 for s in assign_statuses), f"Unexpected assignment statuses: {assign_statuses}"

        ctx.close()
        browser.close()

    assert not errors, errors


def test_ux32_admin_overview_moodle_dq(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    _, admin_tok, _ = seeded["admin"]
    errors: list[str] = []
    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": admin_tok, "url": BASE}])
        page = ctx.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(f"{BASE}/admin", wait_until="domcontentloaded")
        page.wait_for_function("() => typeof window.switchAdminTab === 'function'", timeout=15000)
        assert page.locator("#tab-home-overview").is_visible()

        # Moodle export on empty/non-failing dataset returns either CSV or graceful toast without raw 409 JSON navigation
        page.evaluate("window.switchAdminTab('tab-user-analytics')")
        page.wait_for_timeout(250)
        moodle_btn = page.locator("button[onclick='exportMoodleGrades()']")
        if moodle_btn.is_visible():
            moodle_btn.click()
            page.wait_for_timeout(500)
            assert "/admin" in page.url

        # Data quality table headers should never collide horizontally
        page.evaluate("window.switchAdminTab('tab-data-quality')")
        page.wait_for_function("!document.querySelector('#dq-table-body')?.textContent.includes('Проверка наборов данных')", timeout=20000)
        overlap = page.evaluate("""() => {
            const ths = Array.from(document.querySelectorAll('#tab-data-quality table th')).map(el => el.getBoundingClientRect());
            for (let i = 0; i < ths.length - 1; i++) {
                if (ths[i].width > 0 && ths[i+1].width > 0 && ths[i].right > ths[i+1].left + 1) return true;
            }
            return false;
        }""")
        assert not overlap, "Data Quality table headers overlapped horizontally"
        ctx.close()
        browser.close()

    assert not errors, errors


def test_ux32_studio_labels_doubleclick_print(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    _, student_tok, _ = seeded["student"]
    errors: list[str] = []
    glyph_errors: list[str] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": student_tok, "url": BASE}])
        page = ctx.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.on("console", lambda msg: glyph_errors.append(msg.text) if msg.type == "error" and ("glyph" in msg.text.lower() or "st-labels" in msg.text.lower()) else None)

        page.goto(f"{BASE}/studio", wait_until="load")
        page.wait_for_function("() => window._studioReady === true && (document.getElementById('st-status')?.textContent || '').includes('Карта готова')", timeout=25000)

        # Toggle Подписи МО -> HTML markers appear with 0 glyphs errors
        page.check("#st-names")
        page.wait_for_function("() => document.querySelectorAll('.st-map-label').length > 0", timeout=10000)
        assert not glyph_errors, f"Studio glyph/label errors: {glyph_errors}"

        # Double-click save creates only 1 project
        unique_title = f"StudioDblClick-{uuid.uuid4().hex[:6]}"
        page.fill("#st-title", unique_title)
        page.evaluate("""() => {
            document.getElementById('st-save').click();
            document.getElementById('st-save').click();
        }""")
        page.wait_for_function("() => (document.getElementById('st-status')?.textContent || '').includes('Карта сохранена')", timeout=15000)
        count = page.evaluate("""async (title) => {
            const r = await fetch('/api/laboratory/projects');
            const d = await r.json();
            return (d.projects || []).filter(p => p.title && p.title.includes(title)).length;
        }""", unique_title)
        assert count == 1, f"Expected 1 project created on double-click, got {count}"

        # Print Preview sheet fits inside dialog
        page.click("#st-preview")
        page.locator("#st-print-dialog[open]").wait_for(state="visible", timeout=5000)
        fits = page.evaluate("""() => {
            const dlg = document.getElementById('st-print-dialog');
            const sheet = document.getElementById('st-print-sheet');
            return sheet.getBoundingClientRect().width <= dlg.clientWidth + 4;
        }""")
        assert fits, "Print sheet overflows print dialog width"
        page.click("#st-print-close")
        ctx.close()
        browser.close()

    assert not errors, errors


def test_ux32_laboratory_export_doubleclick_mobile(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    _, student_tok, _ = seeded["student"]
    errors: list[str] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": student_tok, "url": BASE}])
        page = ctx.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))

        page.goto(f"{BASE}/laboratory", wait_until="domcontentloaded")
        page.wait_for_function("() => window._labReady === true", timeout=25000)

        # Portaled export dropdown is unclipped
        page.click("#lab-ws-export-btn")
        menu = page.locator("#lab-ws-export-menu")
        menu.wait_for(state="visible", timeout=5000)
        box = menu.bounding_box()
        assert box is not None and box["height"] >= 70 and box["y"] + box["height"] <= 900
        page.keyboard.press("Escape")
        menu.wait_for(state="hidden", timeout=5000)

        # Double-click #lab-proj-save creates 1 project
        unique_title = f"LabDblClick-{uuid.uuid4().hex[:6]}"
        page.click(".lab-tab[data-tab='projects']")
        page.fill("#lab-proj-title", unique_title)
        page.evaluate("""() => {
            document.getElementById('lab-proj-save').click();
            document.getElementById('lab-proj-save').click();
        }""")
        page.wait_for_function("() => (document.getElementById('lab-proj-notice')?.textContent || '').includes('Исследование сохранено')", timeout=15000)
        count = page.evaluate("""async (title) => {
            const r = await fetch('/api/laboratory/projects');
            const d = await r.json();
            return (d.projects || []).filter(p => p.title === title).length;
        }""", unique_title)
        assert count == 1, f"Expected 1 laboratory project on double-click, got {count}"

        # Mobile drawer non-overlap & close button on fresh 390x844 mobile session
        m_page = ctx.new_page()
        m_page.on("pageerror", lambda err: errors.append(str(err)))
        m_page.set_viewport_size({"width": 390, "height": 844})
        m_page.goto(f"{BASE}/laboratory", wait_until="domcontentloaded")
        m_page.wait_for_function("() => window._labReady === true", timeout=25000)
        m_page.click("#lab-toggle-layers")
        assert not m_page.locator("#lab-layers-panel").evaluate("el => el.classList.contains('collapsed')")
        assert m_page.locator("#lab-results-panel").evaluate("el => el.classList.contains('collapsed')")

        m_page.click("#lab-toggle-results")
        assert m_page.locator("#lab-layers-panel").evaluate("el => el.classList.contains('collapsed')")
        assert not m_page.locator("#lab-results-panel").evaluate("el => el.classList.contains('collapsed')")

        m_page.click("#lab-results-close")
        assert m_page.locator("#lab-results-panel").evaluate("el => el.classList.contains('collapsed')")
        m_page.close()
        ctx.close()
        browser.close()

    assert not errors, errors


def test_ux32_practicum_and_analytics(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    _, student_tok, _ = seeded["student"]
    errors: list[str] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": student_tok, "url": BASE}])
        page = ctx.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))

        # Practicum completion screen & mobile overflow
        page.goto(f"{BASE}/practicum", wait_until="domcontentloaded")
        page.wait_for_function("() => !document.getElementById('prac-counter')?.textContent.includes('Загрузка')", timeout=15000)
        counter_txt = page.locator("#prac-counter").inner_text()
        assert "/" in counter_txt
        total = int(counter_txt.split("/")[-1].strip())
        for _ in range(total):
            page.click("button[onclick='nextPracticumTask()']")
        page.locator("#prac-session-summary").wait_for(state="visible", timeout=5000)
        page.click("#prac-restart-btn")
        assert "1 /" in page.locator("#prac-counter").inner_text()

        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(150)
        assert page.evaluate("document.documentElement.scrollWidth - window.innerWidth") <= 2

        # Analytics tab switch preserves valid zoom >= 4 and avoids 390px horizontal overflow
        page.set_viewport_size({"width": 1366, "height": 900})
        page.goto(f"{BASE}/analytics", wait_until="domcontentloaded")
        page.wait_for_function("() => document.querySelectorAll('#hist-map .leaflet-tile, #hist-map path').length > 0", timeout=20000)
        page.click("#tab-btn-landcover")
        page.wait_for_timeout(300)
        page.click("#tab-btn-historical")
        page.wait_for_timeout(300)
        hist_zoom_ok = page.evaluate("""() => {
            const paths = document.querySelectorAll('#hist-map path.leaflet-interactive');
            if (!paths.length) return false;
            const rect = paths[0].getBoundingClientRect();
            return rect.width > 5 || paths.length > 5;
        }""")
        assert hist_zoom_ok

        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(150)
        for tab_btn in ("#tab-btn-historical", "#tab-btn-landcover", "#tab-btn-compare"):
            page.click(tab_btn)
            page.wait_for_timeout(200)
            ov = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert ov <= 2, f"Analytics mobile overflow {ov}px on {tab_btn}"

        ctx.close()
        browser.close()

    assert not errors, errors


def test_ux32_quick_start_and_basemap_fallback_attribution(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    _, student_tok, _ = seeded["student"]
    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": student_tok, "url": BASE}])
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/tiles/carto/**", lambda route: route.fulfill(status=503, content_type="text/plain", body="unavailable"))

        page.goto(f"{BASE}/", wait_until="domcontentloaded")
        page.locator("#quick-start summary").click()
        assert page.locator("#quick-start").get_attribute("open") is not None
        assert page.locator("#quick-start a[href='/education']").is_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 2
        page.set_viewport_size({"width": 1366, "height": 900})
        # The decorative landing scene must never be presented as DEM data.
        page.locator("#hero-section .hero-map-credit").get_by_text("не реальные данные DEM").wait_for()
        assert "CARTO" not in page.locator("#hero-section .hero-map-credit").inner_text()

        page.goto(f"{BASE}/practicum", wait_until="domcontentloaded")
        page.locator("#prac-map .leaflet-control-attribution").get_by_text("Esri").wait_for(timeout=15000)
        assert "CARTO" not in page.locator("#prac-map .leaflet-control-attribution").inner_text()

        page.goto(f"{BASE}/analytics", wait_until="domcontentloaded")
        page.locator("#hist-map .leaflet-control-attribution").get_by_text("Esri").wait_for(timeout=15000)
        assert "CARTO" not in page.locator("#hist-map .leaflet-control-attribution").inner_text()
        assert not errors, errors
        ctx.close()
        browser.close()


def test_ux32_built_regional_maps_load_hydrography_by_default(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    _, student_tok, _ = seeded["student"]
    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        for region, width in (("rostov", 1366), ("krasnodar", 390)):
            ctx = browser.new_context(viewport={"width": width, "height": 844}, service_workers="block")
            ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": student_tok, "url": BASE}])
            page = ctx.new_page()
            page.goto(f"{BASE}/{region}_quiz_map.html", wait_until="load")
            try:
                page.wait_for_function("""region => {
                    const names = performance.getEntriesByType('resource').map(e => e.name);
                    return names.some(n => n.includes(region + '_rivers_')) &&
                           names.some(n => n.includes(region + '_water_bodies_'));
                }""", arg=region, timeout=25000)
            except Exception as exc:
                resources = page.evaluate("performance.getEntriesByType('resource').map(e => e.name).filter(n => n.includes('rivers') || n.includes('water_bodies'))")
                raise AssertionError(f"{region}: {page.url}: hydrography resources {resources}") from exc
            assert page.locator(".leaflet-control-layers-overlays label").filter(has_text="Реки").locator("input").is_checked()
            assert page.locator(".leaflet-control-layers-overlays label").filter(has_text="Водоемы").locator("input").is_checked()
            ctx.close()
        browser.close()
