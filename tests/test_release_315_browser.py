"""Opt-in browser acceptance tests for GeoAtlas 3.1.5 release."""
from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
import tempfile
import time
import uuid
import zipfile

import geopandas as gpd
import pytest
from shapely.geometry import Polygon


BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
DATA_DIR = (
    os.environ.get("GEOATLAS_REL315_BROWSER_DATA_DIR")
    or os.environ.get("GEOATLAS_EDU_BROWSER_DATA_DIR")
    or os.environ.get("GEOATLAS_DATA_DIR")
    or ""
)
pytestmark = pytest.mark.skipif(
    not BASE.startswith(("http://127.0.0.1:", "http://localhost:")),
    reason="Set GEOATLAS_BROWSER_URL to an isolated local server to run 3.1.5 browser acceptance tests",
)


def _launch_browser(playwright):
    channel = os.environ.get("GEOATLAS_BROWSER_CHANNEL")
    kwargs = {"headless": True, "args": ["--enable-unsafe-swiftshader"]}
    if channel:
        kwargs["channel"] = channel
    return playwright.chromium.launch(**kwargs)


def _attach_monitors(page, page_errors: list[str], server_errors: list[tuple[int, str]], label: str) -> None:
    page.on("pageerror", lambda err: page_errors.append(f"{label} {page.url}: {err}"))

    def _on_response(resp):
        if resp.status >= 500 and "/tiles/" not in resp.url:
            server_errors.append((resp.status, resp.url))

    page.on("response", _on_response)


def _assert_clean(page_errors: list[str], server_errors: list[tuple[int, str]]) -> None:
    assert not page_errors, f"Unhandled pageerror(s): {page_errors}"
    assert not server_errors, f"HTTP 5xx response(s): {server_errors}"


def _setup_synthetic_users(monkeypatch) -> dict[str, tuple[int, str, str]]:
    if not DATA_DIR:
        pytest.skip("Set GEOATLAS_DATA_DIR (or GEOATLAS_REL315_BROWSER_DATA_DIR) inside temp dir for DB tests")
    data_dir = Path(DATA_DIR).resolve()
    assert data_dir.is_relative_to(Path(tempfile.gettempdir()).resolve()), f"Unsafe DATA_DIR: {data_dir}"
    assert data_dir.name != "geoatlas_data", "Refusing to use working geoatlas_data directory"

    import auth_service
    import db

    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    monkeypatch.setattr(auth_service, "_CACHED_PEPPER", None)
    db.init_db()

    suffix = uuid.uuid4().hex[:10]
    users: dict[str, tuple[int, str, str]] = {}
    with db._conn() as conn:
        now = time.time()
        for role, name in (
            ("teacher", f"Преподаватель {suffix}"),
            ("student", f"Студент {suffix}"),
            ("admin", f"Администратор {suffix}"),
        ):
            email = f"rel315_{role}_{suffix}@test.invalid"
            cur = conn.execute(
                "INSERT INTO users(email, full_name, role, email_verified, created_at, updated_at) VALUES (?,?,?,1,?,?)",
                (email, name, role, now, now),
            )
            users[role] = (int(cur.lastrowid), secrets.token_urlsafe(32), email)
        conn.commit()
    for uid, tok, _ in users.values():
        db.create_user_session(auth_service.hash_token(tok, "session"), uid)
    return users


def _new_authed_page(browser, token: str, page_errors, server_errors, label: str, *, width=1366, height=900):
    ctx = browser.new_context(
        viewport={"width": width, "height": height},
        service_workers="block",
        accept_downloads=True,
    )
    ctx.add_cookies([{"name": "geoatlas_session", "value": token, "url": BASE}])
    page = ctx.new_page()
    _attach_monitors(page, page_errors, server_errors, label)
    return ctx, page


def _screenshot_path(filename: str) -> Path | None:
    shot_dir = os.environ.get("GEOATLAS_REL315_SCREENSHOT_DIR", "").strip()
    if not shot_dir:
        return None
    out = Path(shot_dir)
    out.mkdir(parents=True, exist_ok=True)
    return out / filename


def _build_synthetic_shapefile_zip(work_dir: Path) -> Path:
    shp = work_dir / "rel315_poly.shp"
    gpd.GeoDataFrame(
        {"CODE": ["01", "02"], "NAME": ["Тестовый Север", "Тестовый Юг"]},
        geometry=[
            Polygon([(39.0, 47.0), (39.2, 47.0), (39.2, 47.2), (39.0, 47.2)]),
            Polygon([(39.2, 47.0), (39.4, 47.0), (39.4, 47.2), (39.2, 47.2)]),
        ],
        crs="EPSG:4326",
    ).to_file(shp, encoding="utf-8")
    zip_path = work_dir / "rel315_poly.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for part in work_dir.glob("rel315_poly.*"):
            if part.suffix != ".zip":
                zf.write(part, part.name)
    return zip_path


def test_release_315_scenario_1_teacher_student_education_flow(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    users = _setup_synthetic_users(monkeypatch)
    suffix = uuid.uuid4().hex[:6]
    page_errors: list[str] = []
    server_errors: list[tuple[int, str]] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        t_ctx, teacher = _new_authed_page(browser, users["teacher"][1], page_errors, server_errors, "S1-T")
        s_ctx, student = _new_authed_page(browser, users["student"][1], page_errors, server_errors, "S1-S")

        # Teacher creates group and invite
        teacher.goto(f"{BASE}/education", wait_until="domcontentloaded", timeout=30000)
        teacher.locator("#edu-teacher").wait_for(state="visible", timeout=15000)
        teacher.wait_for_function("() => document.getElementById('edu-status').textContent === ''", timeout=15000)

        group_name = f"ГЕО-315-{suffix}"
        teacher.fill("#edu-group-form [name='name']", group_name)
        teacher.fill("#edu-group-form [name='discipline']", "Геоинформатика")
        teacher.click("#edu-group-form button[type='submit'], #edu-group-form button")
        group_item = teacher.locator("#edu-teacher-groups .edu-item").filter(has_text=group_name)
        group_item.wait_for(state="visible", timeout=15000)
        group_item.locator("button").click()

        teacher.locator("#edu-invite-create").click()
        teacher.locator("#edu-invite-token").wait_for(state="visible", timeout=15000)
        assert teacher.locator("#edu-invite-copy").is_visible()
        invite_token = teacher.locator("#edu-invite-token").inner_text().split(":", 1)[1].strip()

        # Teacher creates assignment selecting tool and linked atlas, then publishes
        teacher.select_option("#edu-template", "krasnodar_relief")
        teacher.select_option("#edu-assignment-tool", "laboratory")
        if teacher.locator("#edu-assignment-atlas option").count() > 1:
            teacher.select_option("#edu-assignment-atlas", index=1)
        teacher.click("#edu-assignment-form button.ga-btn-primary")
        asg_item = teacher.locator("#edu-teacher-assignments .edu-item").first
        asg_item.wait_for(state="visible", timeout=15000)
        asg_item.locator("button", has_text="Опубликовать").click()
        teacher.wait_for_function(
            "() => document.getElementById('edu-teacher-assignments').textContent.includes('Опубликовано')",
            timeout=15000,
        )

        # Student joins group and checks priority feed & statuses
        student.goto(f"{BASE}/education", wait_until="domcontentloaded", timeout=30000)
        student.locator("#edu-student").wait_for(state="visible", timeout=15000)
        student.wait_for_function("() => document.getElementById('edu-status').textContent === ''", timeout=15000)
        student.fill("#edu-join-form [name='token']", invite_token)
        student.click("#edu-join-form button")
        student.locator("#edu-student-groups .edu-item").filter(has_text=group_name).wait_for(timeout=15000)

        student.locator("#edu-priority-feed .edu-priority-item").first.wait_for(state="visible", timeout=15000)
        assert "Не начато" in student.locator("#edu-priority-feed").inner_text()
        student.locator("#edu-student-assignments .edu-item").first.wait_for(state="visible", timeout=15000)

        # Open tool with ?assignment=...&return=/education and verify back link works
        student.locator("#edu-priority-feed .edu-priority-item button").first.click()
        student.wait_for_url("**/laboratory?assignment=*return=%2Feducation*", timeout=20000)
        student.wait_for_function("() => window._labReady === true", timeout=30000)
        student.locator("#lab-assignment-banner").wait_for(state="visible", timeout=20000)
        back_link = student.locator("a[data-ga-assignment-back='1']").first
        back_link.wait_for(state="visible", timeout=10000)
        assert back_link.get_attribute("href") == "/education"
        back_link.click()
        student.wait_for_url("**/education", timeout=15000)

        # Return to assignment, save & submit project
        student.locator("#edu-priority-feed .edu-priority-item button").first.click()
        student.wait_for_url("**/laboratory?assignment=*", timeout=20000)
        student.wait_for_function("() => window._labReady === true", timeout=30000)
        student.locator("#lab-assignment-banner").wait_for(state="visible", timeout=20000)
        student.locator('.lab-tab[data-tab="projects"]').click()
        proj_title = f"Исследование 315 {suffix}"
        student.fill("#lab-proj-title", proj_title)
        student.fill("#lab-proj-desc", "Тестовый проект студента 3.1.5")
        student.click("#lab-proj-save")
        student.locator("#lab-proj-update").wait_for(state="visible", timeout=15000)
        submit_confirmations = []
        student.once("dialog", lambda dialog: (submit_confirmations.append(dialog.message), dialog.accept()))
        student.click("#lab-assignment-submit")
        assert submit_confirmations and "Отправить" in submit_confirmations[0]
        student.wait_for_url("**/education", timeout=20000)
        student.wait_for_function(
            "() => document.getElementById('edu-student-submissions').textContent.includes('Отправлено')",
            timeout=15000,
        )

        # Teacher reviews, scores, and exports gradebook CSV
        teacher.reload(wait_until="domcontentloaded")
        teacher.locator("#edu-teacher-groups .edu-item").filter(has_text=group_name).locator("button").click()
        teacher.locator("#edu-teacher-submissions .edu-item").first.wait_for(state="visible", timeout=15000)
        teacher.locator("#edu-teacher-submissions .edu-item").first.locator("button").click()
        teacher.locator("#edu-detail").wait_for(state="visible", timeout=15000)
        assert proj_title in teacher.locator("#edu-detail-body").inner_text()
        teacher.fill("#edu-review-form [name='score']", "9.5")
        teacher.fill("#edu-review-form [name='comment']", "Принято по критериям 3.1.5")
        teacher.locator("#edu-review-form button.ga-btn-primary").click()
        teacher.locator("#edu-detail").wait_for(state="hidden", timeout=15000)
        teacher.wait_for_function(
            "() => document.getElementById('edu-teacher-submissions').textContent.includes('Проверено')",
            timeout=15000,
        )
        with teacher.expect_download() as dl:
            teacher.click("#edu-gradebook")
        assert dl.value.suggested_filename == "geoatlas-gradebook.csv"

        # Student sees reviewed score, "Мои материалы", and /account/privacy link
        student.reload(wait_until="domcontentloaded")
        student.wait_for_function(
            "() => document.getElementById('edu-student-submissions').textContent.includes('Проверено')",
            timeout=15000,
        )
        assert "9.5" in student.locator("#edu-student-submissions").inner_text()
        assert proj_title in student.locator("#edu-projects").inner_text()
        priv_link = student.locator("#edu-materials a[href='/account/privacy']")
        assert priv_link.is_visible()

        shot_1366 = _screenshot_path("rel315_after_education_1366.png")
        if shot_1366:
            student.set_viewport_size({"width": 1366, "height": 900})
            student.wait_for_timeout(150)
            student.screenshot(path=str(shot_1366))

        shot_390 = _screenshot_path("rel315_after_education_390.png")
        if shot_390:
            student.set_viewport_size({"width": 390, "height": 844})
            student.wait_for_timeout(150)
            student.screenshot(path=str(shot_390))

        t_ctx.close()
        s_ctx.close()
        browser.close()
    _assert_clean(page_errors, server_errors)


def test_release_315_scenario_2_atlases_catalog_reader_and_progress(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    users = _setup_synthetic_users(monkeypatch)
    page_errors: list[str] = []
    server_errors: list[tuple[int, str]] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        s_ctx, page = _new_authed_page(browser, users["student"][1], page_errors, server_errors, "S2-Atlases")

        page.goto(f"{BASE}/atlases", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function("() => document.querySelectorAll('.at-atlas-card').length >= 2", timeout=20000)
        initial_count = page.locator(".at-atlas-card").count()
        assert str(initial_count) in page.locator("#at-library-count").inner_text()

        # Search and filter, then reset
        page.fill("#at-q", "Ростов")
        page.locator("#at-reset-filters").wait_for(state="visible", timeout=10000)
        page.wait_for_function("() => document.querySelectorAll('.at-atlas-card').length >= 1", timeout=10000)
        page.click("#at-reset-filters")
        page.wait_for_function(
            f"() => document.querySelectorAll('.at-atlas-card').length === {initial_count}",
            timeout=10000,
        )

        shot_atlases = _screenshot_path("rel315_after_atlases_1366.png")
        if shot_atlases:
            page.screenshot(path=str(shot_atlases))

        # Open reader, verify TOC, step chapters forward/back, mark self-complete
        page.locator(".at-atlas-card button").first.click()
        page.locator("#at-reader-view").wait_for(state="visible", timeout=15000)
        page.locator("#at-chapters-nav button").first.wait_for(state="visible", timeout=15000)
        assert "Глава 1" in page.locator("#at-chapter-position").inner_text()

        page.click("#at-next-ch")
        page.wait_for_function(
            "() => document.getElementById('at-chapter-position').textContent.includes('Глава 2')",
            timeout=10000,
        )
        page.click("#at-prev-ch")
        page.wait_for_function(
            "() => document.getElementById('at-chapter-position').textContent.includes('Глава 1')",
            timeout=10000,
        )

        page.click("#at-self-complete-btn")
        page.wait_for_function(
            "() => document.getElementById('at-chapter-progress-note').textContent.includes('отмечена вами')",
            timeout=15000,
        )

        s_ctx.close()
        browser.close()
    _assert_clean(page_errors, server_errors)


def test_release_315_scenario_3_researcher_analytics_to_laboratory(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    users = _setup_synthetic_users(monkeypatch)
    suffix = uuid.uuid4().hex[:6]
    page_errors: list[str] = []
    server_errors: list[tuple[int, str]] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx, page = _new_authed_page(browser, users["student"][1], page_errors, server_errors, "S3-Researcher")

        page.goto(f"{BASE}/analytics", wait_until="domcontentloaded", timeout=30000)
        page.locator("#hist-map.leaflet-container").wait_for(state="visible", timeout=20000)

        search_input = page.locator("#an-hist-ws-search input.ga-ws-search-input")
        search_input.fill("вешен")
        page.locator("#an-hist-ws-search .ga-ws-search-item").first.wait_for(state="visible", timeout=10000)
        page.locator("#an-hist-ws-search .ga-ws-search-item").first.click()
        page.locator("#an-hist-object-card.ga-ws-card").wait_for(state="visible", timeout=10000)

        lab_link = page.locator("#an-hist-object-card a[href*='/laboratory']")
        lab_href = lab_link.get_attribute("href")
        assert lab_href and "region=" in lab_href and "oktmo=" in lab_href
        lab_link.click()

        page.wait_for_url("**/laboratory?region=*oktmo=*", timeout=20000)
        page.wait_for_function("() => window._labReady === true", timeout=30000)
        page.locator("#lab-object-card.ga-ws-card").wait_for(state="visible", timeout=15000)

        page.locator('.lab-tab[data-tab="projects"]').click()
        proj_title = f"Исследователь Вешенская {suffix}"
        page.fill("#lab-proj-title", proj_title)
        page.fill("#lab-proj-desc", "Переход из Аналитики в Лабораторию")
        page.click("#lab-proj-save")
        page.locator("#lab-proj-update").wait_for(state="visible", timeout=15000)

        page.goto(f"{BASE}/education", wait_until="domcontentloaded", timeout=30000)
        page.locator("#edu-projects").wait_for(state="visible", timeout=15000)
        page.wait_for_function(
            f"() => document.getElementById('edu-projects').textContent.includes({proj_title!r})",
            timeout=15000,
        )

        ctx.close()
        browser.close()
    _assert_clean(page_errors, server_errors)


def test_release_315_scenario_4_admin_map_manager_and_auth_guard(tmp_path, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    users = _setup_synthetic_users(monkeypatch)
    zip_path = _build_synthetic_shapefile_zip(tmp_path)
    page_errors: list[str] = []
    server_errors: list[tuple[int, str]] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)

        # Guest must be redirected to /login on /map/rostov
        anon_ctx = browser.new_context(viewport={"width": 1366, "height": 900}, service_workers="block")
        anon = anon_ctx.new_page()
        _attach_monitors(anon, page_errors, server_errors, "S4-Guest")
        anon.goto(f"{BASE}/map/rostov", wait_until="domcontentloaded", timeout=30000)
        assert "/login" in anon.url
        anon_ctx.close()

        # Admin imports, previews, verifies, and publishes a synthetic map via UI
        a_ctx, admin = _new_authed_page(browser, users["admin"][1], page_errors, server_errors, "S4-Admin")
        admin.goto(f"{BASE}/admin", wait_until="domcontentloaded", timeout=30000)
        admin.locator("button[data-tab='tab-maps']").click()
        admin.locator("#map-upload-form").wait_for(state="visible", timeout=15000)

        map_title = f"Полигон 315 {uuid.uuid4().hex[:5]}"
        admin.fill("#upload-region-name", map_title)
        admin.set_input_files("#map-file-input", str(zip_path))
        admin.wait_for_function("() => !document.getElementById('btn-upload-map').disabled", timeout=10000)
        admin.click("#btn-upload-map")

        admin.locator("#mm-wizard").wait_for(state="visible", timeout=20000)
        admin.select_option("#mm-name-field", "NAME")
        admin.select_option("#mm-id-field", "CODE")
        admin.fill("#mm-source", "Тестовая фикстура GeoAtlas")
        admin.fill("#mm-license", "CC0")
        admin.fill("#mm-source-date", "2026-01-01")
        admin.click("#mm-configure")

        admin.locator("#mm-preview-panel").wait_for(state="visible", timeout=20000)
        admin.locator("#mm-preview-map.leaflet-container").wait_for(state="visible", timeout=15000)
        admin.click("#mm-verify")
        admin.locator("#mm-publish-panel").wait_for(state="visible", timeout=20000)

        admin.check("#mm-rights")
        admin.check("#mm-legal")
        admin.click("#mm-publish")
        admin.wait_for_function(
            "() => document.getElementById('mm-message').textContent.includes('/map/')",
            timeout=20000,
        )
        msg = admin.locator("#mm-message").inner_text()
        match = re.search(r"/map/[A-Za-z0-9_-]+", msg)
        assert match, f"Published slug not found in: {msg}"
        map_path = match.group(0)
        a_ctx.close()

        # Student opens published map
        s_ctx, student = _new_authed_page(browser, users["student"][1], page_errors, server_errors, "S4-StudentMap")
        student.goto(f"{BASE}{map_path}", wait_until="domcontentloaded", timeout=30000)
        student.locator("#um-map.leaflet-container").wait_for(state="visible", timeout=20000)
        student.locator("#um-map .leaflet-interactive").first.wait_for(timeout=15000)
        s_ctx.close()

        browser.close()
    _assert_clean(page_errors, server_errors)


def test_release_315_scenario_5_accessibility_and_slideshow(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    users = _setup_synthetic_users(monkeypatch)
    page_errors: list[str] = []
    server_errors: list[tuple[int, str]] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx, page = _new_authed_page(browser, users["student"][1], page_errors, server_errors, "S5-A11y")

        # 1. Skip-link on Tab across key routes + keyboard nav menu Escape focus return
        for route in ("/", "/analytics", "/education", "/atlases"):
            page.goto(f"{BASE}{route}", wait_until="domcontentloaded", timeout=30000)
            page.locator(".ga-skip-link").wait_for(state="attached", timeout=15000)
            page.keyboard.press("Tab")
            focused_skip = page.evaluate(
                """() => {
                    const el = document.activeElement;
                    if (!el || !el.classList.contains('ga-skip-link')) return false;
                    const r = el.getBoundingClientRect();
                    return r.left >= 0 && r.top >= 0 && r.width > 0 && r.height > 0;
                }"""
            )
            assert focused_skip, f"Skip link did not receive visible focus on Tab at {route}"

            # Keyboard open "Все разделы" and close with Escape returning focus to #ga-more-btn
            more_btn = page.locator("#ga-more-btn")
            more_btn.focus()
            page.keyboard.press("Enter")
            assert page.locator("#ga-more-menu.open").count() == 1, f"More menu did not open via keyboard on {route}"
            page.keyboard.press("Escape")
            assert page.locator("#ga-more-menu.open").count() == 0
            assert page.evaluate("() => document.activeElement?.id === 'ga-more-btn'"), route

        # 2. Chart Data Table (.ga-chart-table-wrap) on /analytics after selecting territory
        page.goto(f"{BASE}/analytics", wait_until="domcontentloaded", timeout=30000)
        page.locator("#hist-map.leaflet-container").wait_for(state="visible", timeout=20000)
        page.locator("#an-hist-ws-search input.ga-ws-search-input").fill("вешен")
        page.locator("#an-hist-ws-search .ga-ws-search-item").first.wait_for(state="visible", timeout=10000)
        page.locator("#an-hist-ws-search .ga-ws-search-item").first.click()
        chart_tbl = page.locator("details.ga-chart-table-wrap[data-ga-for='hist-chart']")
        chart_tbl.wait_for(state="visible", timeout=15000)
        chart_tbl.locator("summary").click()
        assert chart_tbl.locator("table tbody tr").count() >= 1

        # 3. Home slideshow preservation
        page.goto(f"{BASE}/", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_function(
            "() => typeof setupSlidePresentationController === 'function' && Array.isArray(window.slideElementsList) && window.slideElementsList.length === 8",
            timeout=15000,
        )
        assert page.evaluate("() => currentSlideIndex") == 0
        shot_home = _screenshot_path("rel315_after_home_1366.png")
        if shot_home:
            page.screenshot(path=str(shot_home))

        page.mouse.move(1100, 500)
        page.mouse.wheel(0, 600)
        page.wait_for_function("() => currentSlideIndex === 1 && !isSlideAnimating", timeout=10000)
        assert page.locator(".hud-dot.active").get_attribute("data-slide") == "1"

        ctx.close()
        browser.close()
    _assert_clean(page_errors, server_errors)


@pytest.mark.parametrize("width", [320, 390, 768, 1024, 1366, 1920, 2560])
def test_release_315_responsive_and_themes(width, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    users = _setup_synthetic_users(monkeypatch)
    page_errors: list[str] = []
    server_errors: list[tuple[int, str]] = []

    with playwright.sync_playwright() as p:
        browser = _launch_browser(p)
        ctx, page = _new_authed_page(
            browser,
            users["student"][1],
            page_errors,
            server_errors,
            f"Resp-{width}",
            width=width,
            height=900 if width >= 1024 else 844,
        )
        for route in ("/", "/analytics", "/education", "/atlases", "/account/privacy"):
            page.goto(f"{BASE}{route}", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(350)
            for theme in ("light", "dark"):
                page.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
                page.wait_for_timeout(80)
                ov = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert ov <= 2, f"Horizontal overflow {ov}px on {route} at {width}px ({theme})"
                # Wide tables must stay within local scroll containers without expanding viewport
                table_overflows = page.evaluate(
                    """() => {
                        return [...document.querySelectorAll('table')].filter(tbl => {
                            const rect = tbl.getBoundingClientRect();
                            if (rect.width === 0) return false;
                            const wrap = tbl.closest('.edu-table-wrap, .ga-table-wrap, .table-wrap, .table-responsive, .at-table-wrap');
                            return rect.width > window.innerWidth + 2 && !wrap;
                        }).length;
                    }"""
                )
                assert table_overflows == 0, f"Unwrapped wide table on {route} at {width}px ({theme})"

        ctx.close()
        browser.close()
    _assert_clean(page_errors, server_errors)
