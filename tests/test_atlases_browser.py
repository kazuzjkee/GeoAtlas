"""Opt-in full end-to-end Playwright test for GeoAtlas 3.0 Educational Atlases (/atlases)."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import tempfile
import time
import uuid

import pytest

BASE_URL = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
DATA_DIR = os.environ.get("GEOATLAS_ATLAS_BROWSER_DATA_DIR", "")
pytestmark = pytest.mark.skipif(
    not BASE_URL.startswith(("http://127.0.0.1:", "http://localhost:")) or not DATA_DIR,
    reason="Set GEOATLAS_BROWSER_URL and GEOATLAS_ATLAS_BROWSER_DATA_DIR to run browser QA",
)


def test_atlases_full_teacher_student_flow_responsive_and_pdf(tmp_path, monkeypatch):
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

    art_dir = Path(os.environ.get("GEOATLAS_ATLAS_ART_DIR") or tmp_path)
    art_dir.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []

    suffix = uuid.uuid4().hex[:10]
    tokens: dict[str, tuple[int, str]] = {}
    with db._conn() as conn:
        now = time.time()
        for role, name in (("teacher", "Преподаватель Атлас"), ("student", "Студент Атлас")):
            cur = conn.execute(
                "INSERT INTO users(email, full_name, role, created_at, updated_at) VALUES (?,?,?,?,?)",
                (f"atlas_{role}_{suffix}@sfedu.test", name, role, now, now),
            )
            tokens[role] = (int(cur.lastrowid), secrets.token_urlsafe(32))
        conn.commit()
    for uid, tok in tokens.values():
        db.create_user_session(auth_service.hash_token(tok, "session"), uid)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        # 1. Library & Reader (anonymous) + responsive check across 5 widths and both themes + PDF
        anon_ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        page = anon_ctx.new_page()
        page.on("pageerror", lambda err: errors.append(f"PAGEERROR: {err}"))
        page.goto(f"{BASE_URL}/atlases", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => document.querySelectorAll('.at-atlas-card').length >= 2", timeout=20000)
        assert page.locator("#at-new-btn").is_hidden()
        page.screenshot(path=str(art_dir / "atlases_library_1366.png"))

        page.click(".at-atlas-card button")
        page.wait_for_function("() => document.getElementById('at-chapter-body').textContent.includes('55 муниципальными')", timeout=20000)
        page.evaluate("document.documentElement.dataset.theme = 'dark'")
        page.wait_for_timeout(200)
        page.screenshot(path=str(art_dir / "atlases_reader_dark_1366.png"))
        page.evaluate("document.documentElement.dataset.theme = 'light'")

        for theme in ("light", "dark"):
            page.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
            for w in (320, 390, 768, 1366, 1920):
                page.set_viewport_size({"width": w, "height": 900})
                page.wait_for_timeout(120)
                ov = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert ov <= 2, f"Overflow {ov}px on /atlases ({theme}, {w}px)"
                if theme == "light" and w == 390:
                    page.evaluate("window.scrollTo(0, 0)")
                    page.screenshot(path=str(art_dir / "atlases_mobile_390.png"))

        page.set_viewport_size({"width": 1366, "height": 900})
        page.evaluate("window.__printed = false; window.print = () => { window.__printed = true; };")
        page.click("#at-pdf-btn")
        page.wait_for_function("() => window.__printed === true && document.querySelectorAll('#at-print-book .at-print-chapter').length === 8", timeout=15000)
        pdf_path = art_dir / "atlas_export.pdf"
        page.emulate_media(media="print")
        page.pdf(path=str(pdf_path), format="A4", print_background=True)
        assert pdf_path.stat().st_size > 10_000 and pdf_path.read_bytes().startswith(b"%PDF")
        page.emulate_media(media="screen")
        anon_ctx.close()

        # 2. Teacher creates group, assignment, creates/publishes atlas, assigns to group
        t_ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        t_ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": tokens["teacher"][1], "url": BASE_URL}])
        t_page = t_ctx.new_page()
        t_page.on("pageerror", lambda err: errors.append(f"T_PAGEERROR: {err}"))

        t_page.goto(f"{BASE_URL}/education", wait_until="domcontentloaded", timeout=30000)
        t_page.locator("#edu-teacher").wait_for(state="visible", timeout=15000)
        t_page.wait_for_function("() => document.getElementById('edu-status').textContent === ''", timeout=15000)
        t_page.fill("#edu-group-form input[name='name']", "ГЕО-301")
        t_page.fill("#edu-group-form input[name='discipline']", "Физическая география")
        t_page.click("#edu-group-form button")
        t_page.wait_for_function("() => document.getElementById('edu-teacher-groups').textContent.includes('ГЕО-301')", timeout=15000)
        t_page.click("#edu-teacher-groups button")
        t_page.click("#edu-invite-create")
        t_page.wait_for_function("() => !document.getElementById('edu-invite-token').hidden", timeout=15000)
        token = t_page.text_content("#edu-invite-token").split(":")[-1].strip()

        t_page.select_option("#edu-template", index=1)
        t_page.click("#edu-assignment-form button.ga-btn-primary")
        t_page.wait_for_function("() => document.getElementById('edu-teacher-assignments').textContent.length > 10", timeout=15000)
        t_page.locator("#edu-teacher-assignments button").nth(1).click()
        t_page.wait_for_function("() => document.getElementById('edu-teacher-assignments').textContent.includes('Опубликовано')", timeout=15000)

        t_page.goto(f"{BASE_URL}/atlases", wait_until="domcontentloaded", timeout=30000)
        t_page.wait_for_selector("#at-new-btn", state="visible", timeout=15000)
        t_page.click("#at-new-btn")
        t_page.locator("#at-b-title").wait_for(state="visible", timeout=15000)
        t_page.fill("#at-b-title", "Авторский курс ЮФУ")
        t_page.screenshot(path=str(art_dir / "atlases_builder_1366.png"))
        t_page.click("#at-b-publish")
        t_page.wait_for_function("() => document.getElementById('at-status').textContent.includes('Опубликована версия v1')", timeout=15000)
        t_page.click("#at-b-preview")
        t_page.wait_for_function("() => document.getElementById('at-reader-title').textContent.includes('Авторский курс')", timeout=15000)
        atlas_url = t_page.url

        t_page.click("#at-open-assign-btn")
        t_page.wait_for_function("() => document.querySelectorAll('#at-assign-group option').length >= 1", timeout=15000)
        t_page.click("#at-assign-form button[type='submit']")
        t_page.wait_for_function("() => document.getElementById('at-status').textContent.includes('Атлас назначен группе')", timeout=15000)

        # 3. Student joins group, completes chapter, saves & submits lab project
        s_ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        s_ctx.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": tokens["student"][1], "url": BASE_URL}])
        s_page = s_ctx.new_page()
        s_page.on("pageerror", lambda err: errors.append(f"S_PAGEERROR: {err}"))

        s_page.goto(f"{BASE_URL}/education", wait_until="domcontentloaded", timeout=30000)
        s_page.locator("#edu-student").wait_for(state="visible", timeout=15000)
        s_page.wait_for_function("() => document.getElementById('edu-status').textContent === ''", timeout=15000)
        s_page.fill("#edu-join-form input[name='token']", token)
        s_page.click("#edu-join-form button")
        s_page.wait_for_function("() => document.getElementById('edu-assigned-atlases').textContent.includes('Авторский курс ЮФУ')", timeout=15000)
        s_page.click("#edu-assigned-atlases button")
        s_page.wait_for_function("() => document.getElementById('at-reader-title')?.textContent?.includes('Авторский курс')", timeout=15000)
        s_page.click("#at-self-complete-btn")
        s_page.wait_for_function("() => document.getElementById('at-chapter-progress-note').textContent.includes('отмечена вами')", timeout=15000)

        s_page.evaluate("""async () => {
            const p = await fetch('/api/laboratory/projects', {
                method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({title: 'Работа студента', region: 'krasnodar', state: {layers: [], objects: []}})
            });
            if (!p.ok) throw new Error('Lab project save failed');
        }""")
        s_page.goto(f"{BASE_URL}/education", wait_until="domcontentloaded", timeout=30000)
        s_page.wait_for_function("() => document.querySelectorAll('#edu-student-assignments select option').length >= 2", timeout=15000)
        proj_val = s_page.eval_on_selector("#edu-student-assignments select", "el => el.options[1].value")
        s_page.select_option("#edu-student-assignments select", proj_val)
        s_page.click("#edu-student-assignments button.ga-btn-primary")
        s_page.wait_for_function("() => document.getElementById('edu-student-submissions').textContent.includes('Отправлено')", timeout=15000)

        # 4. Teacher grades submission & student sees result
        t_page.goto(f"{BASE_URL}/education", wait_until="domcontentloaded", timeout=30000)
        t_page.wait_for_function("() => document.getElementById('edu-teacher-submissions').textContent.includes('Студент Атлас')", timeout=15000)
        t_page.click("#edu-teacher-submissions button")
        t_page.fill("#edu-review-form input[name='score']", "9.5")
        t_page.fill("#edu-review-form textarea[name='comment']", "Отлично!")
        t_page.click("#edu-review-form button.ga-btn-primary")
        t_page.wait_for_function("() => document.getElementById('edu-teacher-submissions').textContent.includes('Проверено')", timeout=15000)

        s_page.reload(wait_until="domcontentloaded")
        s_page.wait_for_function("() => document.getElementById('edu-student-submissions').textContent.includes('9.5')", timeout=15000)

        t_page.goto(atlas_url, wait_until="domcontentloaded", timeout=30000)
        t_page.locator("#at-open-assign-btn").wait_for(state="visible", timeout=15000)
        t_page.click("#at-open-assign-btn")
        t_page.wait_for_function("() => document.getElementById('at-group-progress-wrap').textContent.includes('Студент Атлас')", timeout=15000)

        s_ctx.close()
        t_ctx.close()
        browser.close()

    assert not errors, f"Browser errors: {errors}"
