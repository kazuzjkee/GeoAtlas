"""Opt-in end-to-end Education workflow on a local server with isolated SQLite."""

from __future__ import annotations

import os
from pathlib import Path
import secrets
import tempfile
import time
import uuid

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
DATA_DIR = os.environ.get("GEOATLAS_EDU_BROWSER_DATA_DIR", "")
pytestmark = pytest.mark.skipif(
    not BASE.startswith(("http://127.0.0.1:", "http://localhost:")) or not DATA_DIR,
    reason="Run only on a local server with GEOATLAS_EDU_BROWSER_DATA_DIR",
)


def test_education_group_research_review_and_responsive(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    data_dir = Path(DATA_DIR).resolve()
    assert data_dir.is_relative_to(Path(tempfile.gettempdir()).resolve())
    assert data_dir.name != "geoatlas_data"

    import auth_service
    import db
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    monkeypatch.setattr(auth_service, "_CACHED_PEPPER", None)
    db.init_db()
    suffix = uuid.uuid4().hex[:12]
    tokens = {}
    with db._conn() as conn:
        now = time.time()
        for role in ("teacher", "student"):
            cur = conn.execute("""INSERT INTO users(email,full_name,role,created_at,updated_at)
                VALUES (?,?,?,?,?)""", (f"browser-{role}-{suffix}@test.invalid", f"Browser {role}", role, now, now))
            tokens[role] = (int(cur.lastrowid), secrets.token_urlsafe(32))
        conn.commit()
    for user_id, token in tokens.values():
        db.create_user_session(auth_service.hash_token(token, "session"), user_id)

    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        screenshots = Path(tempfile.gettempdir()) / "geoatlas-232-education-screenshots"
        screenshots.mkdir(exist_ok=True)
        errors = []

        def page_for(role):
            context = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block", accept_downloads=True)
            context.add_cookies([{"name": "geoatlas_session", "value": tokens[role][1], "url": BASE}])
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(BASE + "/education", wait_until="domcontentloaded")
            page.locator("#edu-" + role).wait_for(state="visible")
            assert page.locator("#edu-status").inner_text() == ""
            return context, page

        teacher_context, teacher = page_for("teacher")
        assert teacher.locator('#edu-shortcuts a[href="#edu-teacher-submissions"]').is_visible()
        assert teacher.locator('#edu-shortcuts a[href="#edu-assignment-form"]').is_visible()
        teacher.locator('#edu-group-form [name="name"]').fill("E2E geography " + suffix)
        teacher.locator('#edu-group-form [name="discipline"]').fill("GIS")
        teacher.locator("#edu-group-form button").click()
        group = teacher.locator("#edu-teacher-groups .edu-item").filter(has_text=suffix)
        group.wait_for()
        group.locator("button").click()
        teacher.locator("#edu-invite-create").click()
        teacher.locator("#edu-invite-token").wait_for(state="visible")
        invite = teacher.locator("#edu-invite-token").inner_text().split(": ", 1)[1]

        student_context, student = page_for("student")
        assert student.locator('#edu-shortcuts a[href="#edu-student-assignments"]').is_visible()
        assert student.locator('#edu-shortcuts a[href="#edu-projects"]').is_visible()
        student.locator('#edu-join-form [name="token"]').fill(invite)
        student.locator("#edu-join-form button").click()
        student.locator("#edu-student-groups .edu-item").filter(has_text=suffix).wait_for()

        teacher.locator("#edu-template").select_option("krasnodar_relief")
        teacher.locator("#edu-assignment-form button").first.click()
        assignment = teacher.locator("#edu-teacher-assignments .edu-item").first
        assignment.wait_for()
        assignment.locator("button").nth(1).click()  # publish
        teacher.wait_for_function("document.querySelector('#edu-teacher-assignments').textContent.includes('Опубликовано')")

        student.reload(wait_until="domcontentloaded")
        student.locator("#edu-student-assignments .edu-item").first.wait_for()
        student.locator("#edu-student-assignments .edu-item").first.locator("button").first.click()
        student.wait_for_url("**/laboratory?assignment=*")
        student.wait_for_function("window._labReady === true", timeout=30000)
        student.locator("#lab-assignment-banner").wait_for(state="visible", timeout=30000)
        assert student.locator("#lab-region").input_value() == "krasnodar"
        assert student.locator("#lab-assignment-title").inner_text()
        student.locator('.lab-tab[data-tab="scenarios"]').click()
        student.locator("#lab-scenarios-list .lab-card-sub").nth(1).locator("button").click()
        student.locator("#lab-analysis-output .lab-kpi").first.wait_for(timeout=30000)
        student.locator('.lab-tab[data-tab="projects"]').click()
        student.locator("#lab-proj-title").fill("E2E relief research")
        student.locator("#lab-proj-desc").fill("Measured foothill site")
        student.locator("#lab-proj-save").click()
        student.locator("#lab-proj-update").wait_for(state="visible")
        submit_confirmations = []
        student.once("dialog", lambda dialog: (submit_confirmations.append(dialog.message), dialog.accept()))
        student.locator("#lab-assignment-submit").click()
        assert submit_confirmations and "Отправить" in submit_confirmations[0]
        student.wait_for_url("**/education")
        student.locator("#edu-student-submissions .edu-item").first.wait_for()

        teacher.reload(wait_until="domcontentloaded")
        teacher.locator("#edu-teacher-submissions .edu-item").first.wait_for()
        teacher.locator("#edu-teacher-groups .edu-item").filter(has_text=suffix).locator("button").click()
        teacher.locator("#edu-teacher-submissions .edu-item").first.locator("button").click()
        teacher.locator("#edu-review-map").wait_for(state="visible")
        assert "E2E relief research" in teacher.locator("#edu-detail-body").inner_text()
        teacher.locator('#edu-review-form [name="comment"]').fill("Clarify profile")
        teacher.locator("#edu-return").click()
        teacher.locator("#edu-detail").wait_for(state="hidden")

        student.reload(wait_until="domcontentloaded")
        card = student.locator("#edu-student-assignments .edu-item").first
        card.wait_for()
        card.locator("select").select_option(index=1)
        card.locator("button").nth(1).click()
        student.wait_for_function("document.querySelectorAll('#edu-student-submissions .edu-item').length === 2")

        teacher.reload(wait_until="domcontentloaded")
        teacher.locator("#edu-teacher-submissions .edu-item").first.wait_for()
        teacher.locator("#edu-teacher-groups .edu-item").filter(has_text=suffix).locator("button").click()
        teacher.locator("#edu-teacher-submissions .edu-item").first.locator("button").click()
        teacher.locator('#edu-review-form [name="score"]').fill("9")
        teacher.locator('#edu-review-form [name="comment"]').fill("Good")
        teacher.locator("#edu-review-form button").last.click()
        teacher.locator("#edu-detail").wait_for(state="hidden")
        teacher.wait_for_function("document.querySelector('#edu-teacher-submissions').textContent.includes('Проверено')")
        with teacher.expect_download() as downloaded:
            teacher.locator("#edu-gradebook").click()
        assert downloaded.value.suggested_filename == "geoatlas-gradebook.csv"

        student.reload(wait_until="domcontentloaded")
        student.wait_for_function("document.querySelector('#edu-student-submissions').textContent.includes('Проверено')")
        student.wait_for_function("document.querySelector('#edu-unread-count').textContent.includes('новых')")
        for role, page in (("teacher", teacher), ("student", student)):
            for width in (320, 390, 768, 1366, 1920):
                page.set_viewport_size({"width": width, "height": 900})
                for theme in ("light", "dark"):
                    page.evaluate("theme => document.documentElement.setAttribute('data-theme', theme)", theme)
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), (role, width, theme)
                    page.screenshot(path=str(screenshots / f"{role}-{width}-{theme}.png"))
        assert not errors, errors
        teacher_context.close()
        student_context.close()
        browser.close()
