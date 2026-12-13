"""Opt-in Time Atlas interaction and responsive checks against an isolated local server."""

import os
import secrets
import tempfile
import time
import uuid
from pathlib import Path

import pytest


BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE.startswith(("http://127.0.0.1:", "http://localhost:")),
                                reason="Set GEOATLAS_BROWSER_URL to an isolated local server")


def test_timeline_maps_controls_and_exports():
    playwright = pytest.importorskip("playwright.sync_api")
    screenshots = Path(tempfile.gettempdir()) / "geoatlas-233-timeline-screenshots"
    screenshots.mkdir(exist_ok=True)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1366, "height": 900}, accept_downloads=True, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/timeline?region=rostov&indicator=population_avg&year=2010", wait_until="domcontentloaded")
        page.locator("#tl-status").get_by_text("55 муниципалитетов", exact=False).wait_for(timeout=30000)
        page.wait_for_function("!!document.querySelector('#tl-map-a canvas')")
        assert page.locator("#tl-year").input_value() == "2010"
        assert page.locator("#tl-year option").count() == 15
        fixed_legend = page.locator("#tl-legend").inner_text()
        page.locator("#tl-next").click()
        assert page.locator("#tl-year").input_value() == "2011"
        assert page.locator("#tl-legend").inner_text() == fixed_legend
        page.locator("#tl-play").click()
        page.wait_for_function("document.querySelector('#tl-year').value !== '2011'", timeout=5000)
        page.locator("#tl-play").click()
        assert page.locator("#tl-play").inner_text() == "▶"
        page.locator("#tl-view").select_option("absolute")
        assert "изменение" in page.locator("#tl-view").locator("option:checked").inner_text().lower()
        page.screenshot(path=str(screenshots / "change-map.png"), full_page=True)
        page.locator("#tl-indicator").select_option("births")
        page.wait_for_function("document.querySelector('#tl-legend strong')?.textContent.includes(document.querySelector('#tl-indicator').selectedOptions[0].textContent)")
        page.locator("#tl-compare-toggle").click()
        page.locator("#tl-map-b canvas").wait_for(timeout=30000)
        assert "average_wage" not in page.locator("#tl-indicator-b").evaluate("e => [...e.options].map(o => o.value)")
        page.locator("#tl-indicator-b").select_option("deaths")
        page.wait_for_function("document.querySelector('#tl-year-b option')?.textContent === '2010'")
        page.locator("#tl-year-b").select_option("2010")
        assert page.locator("#tl-year").input_value() != page.locator("#tl-year-b").input_value()
        page.wait_for_function("!!document.querySelector('#tl-map-b').dataset.center")
        before = page.locator("#tl-map-a").get_attribute("data-center")
        page.locator("#tl-map-a").hover()
        page.mouse.wheel(0, 400)
        page.wait_for_function("before => document.querySelector('#tl-map-a').dataset.center !== before", arg=before)
        page.wait_for_function("document.querySelector('#tl-map-a').dataset.center === document.querySelector('#tl-map-b').dataset.center")
        page.screenshot(path=str(screenshots / "compare-side.png"), full_page=True)
        page.locator("#tl-layout").select_option("swipe")
        assert page.locator("#tl-maps").evaluate("e => e.classList.contains('swipe')")
        page.screenshot(path=str(screenshots / "compare-swipe.png"), full_page=True)
        page.locator("#tl-layout").select_option("side")
        page.locator("#tl-compare-toggle").click()
        page.locator("#tl-region").select_option("krasnodar")
        page.locator("#tl-status").get_by_text("44 муниципалитета", exact=False).wait_for(timeout=30000)
        page.locator("#tl-indicator").select_option("average_wage")
        page.wait_for_function("document.querySelector('#tl-legend strong')?.textContent.includes(document.querySelector('#tl-indicator').selectedOptions[0].textContent)")
        assert page.locator("#tl-year option").count() == 16  # 2022 is absent
        assert "2022" not in page.locator("#tl-year").inner_text()
        with page.expect_download() as download:
            page.locator("#tl-csv").click()
        assert download.value.suggested_filename == "geoatlas-timeline.csv"
        with page.expect_download() as download:
            page.locator("#tl-png").click()
        assert download.value.suggested_filename.endswith(".png")
        from PIL import Image
        image = Image.open(download.value.path())
        assert image.width > 200 and image.height > 400
        assert len(image.convert("RGB").getcolors(maxcolors=1000000) or []) > 20
        pdf = page.pdf(print_background=True)
        assert pdf.startswith(b"%PDF") and len(pdf) > 2000
        first_oktmo = page.request.get(BASE + "/api/timeline/series?region=krasnodar&indicator=average_wage").json()["territories"][0]["oktmo"]
        page.goto(BASE + f"/timeline?region=krasnodar&indicator=average_wage&year=2019&year_a=2010&year_end=2024&oktmo={first_oktmo}")
        page.wait_for_function("document.querySelector('#tl-selected-list button') !== null")
        assert page.locator("#tl-year-a").input_value() == "2010"
        assert page.locator("#tl-year-end").input_value() == "2024"
        for width in (320, 390, 768, 1366, 1920):
            page.set_viewport_size({"width": width, "height": 900})
            for theme in ("light", "dark"):
                page.evaluate("theme => document.documentElement.setAttribute('data-theme',theme)", theme)
                page.wait_for_timeout(300)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), (width, theme)
                page.evaluate("scrollTo(0, 0)")
                page.screenshot(path=str(screenshots / f"{width}-{theme}.png"), full_page=True)
        assert not errors, errors
        browser.close()


def test_timeline_education_submission_uses_existing_project(monkeypatch):
    data_dir_raw = os.environ.get("GEOATLAS_TIMELINE_BROWSER_DATA_DIR")
    if not data_dir_raw:
        pytest.skip("Set GEOATLAS_TIMELINE_BROWSER_DATA_DIR for isolated Education integration")
    data_dir = Path(data_dir_raw).resolve()
    assert data_dir.is_relative_to(Path(tempfile.gettempdir()).resolve()) and data_dir.name != "geoatlas_data"
    import auth_service
    import db
    import education_store
    from education_templates import TEMPLATES
    from routers.education import AssignmentSpecification
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    monkeypatch.setattr(auth_service, "_CACHED_PEPPER", None)
    db.init_db()
    suffix, token = uuid.uuid4().hex[:10], secrets.token_urlsafe(32)
    with db._conn() as conn:
        now = time.time()
        teacher = conn.execute("INSERT INTO users(email,full_name,role,created_at,updated_at) VALUES (?,?,?,?,?)",
                               (f"tl-teacher-{suffix}@test.invalid", "Teacher", "teacher", now, now)).lastrowid
        student = conn.execute("INSERT INTO users(email,full_name,role,created_at,updated_at) VALUES (?,?,?,?,?)",
                               (f"tl-student-{suffix}@test.invalid", "Student", "student", now, now)).lastrowid
        conn.commit()
    db.create_user_session(auth_service.hash_token(token, "session"), student)
    group = education_store.create_group(teacher, "Time Atlas", "География", "")
    invite = education_store.create_invite(group["id"], teacher, 1)
    education_store.join_by_invite(student, invite["token"])
    template = next(t for t in TEMPLATES if t["id"] == "timeline_rostov_demography")
    spec = {key: value for key, value in template.items() if key in AssignmentSpecification.model_fields}
    spec["max_score"] = 10
    assignment = education_store.create_assignment(group["id"], teacher, AssignmentSpecification.model_validate(spec).model_dump())
    education_store.set_assignment_status(assignment["id"], teacher, "published")
    with pytest.importorskip("playwright.sync_api").sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        context = browser.new_context(service_workers="block")
        context.add_cookies([{"name": "geoatlas_session", "value": token, "url": BASE}])
        page = context.new_page()
        page.goto(BASE + f"/timeline?assignment={assignment['id']}", wait_until="domcontentloaded")
        page.locator("#tl-save").get_by_text("Сохранить и отправить", exact=False).wait_for(timeout=30000)
        page.locator("#tl-status").get_by_text("55 муниципалитетов", exact=False).wait_for(timeout=30000)
        page.locator("#tl-save").click()
        page.locator("#tl-status").get_by_text("отправлено преподавателю", exact=False).wait_for(timeout=30000)
        sent = education_store.list_submissions(student, False, assignment["id"])
        assert len(sent) == 1
        assert sent[0]["snapshot"]["state"]["timelineAnalysis"]["indicator"] == "population_avg"
        assert len(sent[0]["snapshot"]["state"]["timelineAnalysis"]["results"]) == 55
        project_id = sent[0]["project_id"]
        page.goto(BASE + f"/laboratory?project={project_id}", wait_until="domcontentloaded")
        page.locator('.lab-tab[data-tab="projects"]').click()
        page.locator("#lab-timeline-link").wait_for(state="visible", timeout=30000)
        assert "indicator=population_avg" in page.locator("#lab-timeline-link").get_attribute("href")
        context.close()
        browser.close()


def test_historical_year_follows_indicator_and_links():
    import re
    from urllib.parse import parse_qs, urlsplit

    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1366, "height": 900}, service_workers="block")
        page.set_default_timeout(20000)
        route = BASE + "/analytics?region=krasnodar&oktmo=03601000&indicator=population_avg&year="
        page.goto(route + "2022", wait_until="domcontentloaded")
        label = page.locator("#hist-year-label")
        playwright.expect(label).to_have_text("2022")
        for year in ("2022", "2023"):
            page.locator("#hist-year-pills button", has_text=year).click()
            playwright.expect(label).to_have_text(year)
            for dest in ("timeline", "studio", "lab"):
                link = page.locator("#an-open-" + dest).get_attribute("href")
                params = parse_qs(urlsplit(link).query)
                assert params["year"] == [year] and params["indicator"] == ["population_avg"]
                assert params["region"] == ["krasnodar"] and params["oktmo"] == ["03601000"]
        page.click("#an-open-timeline")
        playwright.expect(page.locator("#tl-year")).to_have_value("2023")
        playwright.expect(page.locator("#tl-top-studio")).to_have_attribute("href", re.compile("year=2023"))
        page.click("#tl-top-studio")
        for field, value in (("region", "krasnodar"), ("indicator", "population_avg"), ("year", "2023")):
            playwright.expect(page.locator("#st-" + field)).to_have_value(value)
        page.goto(route + "1901", wait_until="domcontentloaded")
        playwright.expect(page.locator('#an-ctx-banner [data-code="invalid_year"]')).to_be_visible()
        assert "year=1901" not in page.locator("#an-open-timeline").get_attribute("href")
        browser.close()
