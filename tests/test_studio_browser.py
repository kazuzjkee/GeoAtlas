"""Opt-in browser acceptance for Map Studio against an isolated local server."""

import json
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
SHOTS = Path(tempfile.gettempdir()) / "geoatlas-234-studio-screenshots"


@pytest.mark.parametrize("width", [320, 390, 700, 768, 1366])
def test_studio_mobile_panels_reveal_map_and_keep_controls_accessible(width):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": width, "height": 850}, service_workers="block")
        page.goto(BASE + "/studio", wait_until="domcontentloaded")
        page.wait_for_function("document.querySelector('#st-status').textContent.includes('Карта готова')", timeout=30000)
        data_toggle = page.locator(".st-data .st-panel-toggle")
        settings_toggle = page.locator(".st-settings .st-panel-toggle")
        if width <= 700:
            assert page.locator("#st-map-frame").bounding_box()["y"] < 700
            assert data_toggle.is_visible() and settings_toggle.is_visible()
            assert page.locator("#st-region").is_hidden()
            data_toggle.click()
            assert data_toggle.get_attribute("aria-expanded") == "true"
            page.locator("#st-region").select_option("krasnodar")
            data_toggle.click()
            settings_toggle.click()
            assert page.locator("#st-method").is_visible()
        else:
            assert data_toggle.is_hidden() and page.locator("#st-region").is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2")
        browser.close()


def test_studio_sources_methods_import_exports_and_responsive():
    playwright = pytest.importorskip("playwright.sync_api")
    from PIL import Image
    SHOTS.mkdir(exist_ok=True)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1366, "height": 900}, accept_downloads=True, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(BASE + "/studio", wait_until="domcontentloaded")
        page.locator("#st-status").get_by_text("Карта готова.", exact=True).wait_for(timeout=30000)
        assert page.locator("#st-indicator").input_value() == "population_density"
        assert page.locator("#st-year").input_value() == "2024"
        assert page.locator("#st-legend .st-swatch").count() >= 3
        assert page.locator("#st-secondary-wrap").is_hidden()
        page.locator("#st-class-method").select_option("jenks")
        page.wait_for_function("document.querySelector('#st-breaks').textContent.includes('Границы:')")
        page.locator("#st-method").select_option("symbols")
        assert "Площадь видимого круга" in page.locator("#st-legend").inner_text()
        page.locator("#st-source").select_option("terrain")
        page.wait_for_function("document.querySelector('#st-indicator').value === 'elev_mean_m'")
        page.locator("#st-status").get_by_text("Карта готова.", exact=True).wait_for(timeout=30000)
        assert "Copernicus DEM" in page.locator("#st-data-meta").inner_text()
        page.locator("#st-source").select_option("landcover")
        page.wait_for_function("document.querySelector('#st-year').value === '2021'")
        page.locator("#st-method").select_option("pie")
        page.wait_for_function("document.querySelectorAll('.st-diagram-pie').length > 0")
        visible = page.locator(".st-diagram-pie:visible").count()
        assert 0 < visible <= 55
        assert page.evaluate("""() => { const boxes=[...document.querySelectorAll('.st-diagram-pie')]
            .filter(e=>getComputedStyle(e).display!=='none').map(e=>e.getBoundingClientRect());
            return boxes.every((a,i)=>boxes.slice(i+1).every(b=>a.right<=b.left||b.right<=a.left||a.bottom<=b.top||b.bottom<=a.top)); }""")
        page.screenshot(path=str(SHOTS / "pie-rostov.png"), full_page=True)
        assert "ESA WorldCover" in page.locator("#st-data-meta").inner_text() or "esa-worldcover.org" in page.locator("#st-data-meta").inner_text()
        assert page.locator("#st-legend .st-swatch").count() >= 11
        page.locator("#st-region").select_option("krasnodar")
        page.wait_for_function("document.querySelector('#st-coverage').textContent.includes('44 из 44') && document.querySelectorAll('.st-diagram-pie').length > 0")
        assert "44 из 44" in page.locator("#st-coverage").inner_text()
        page.locator("#st-method").select_option("stacked")
        page.wait_for_function("document.querySelectorAll('.st-diagram-stack').length > 0")
        page.screenshot(path=str(SHOTS / "stacked-krasnodar.png"), full_page=True)
        page.locator("#st-source").select_option("custom")
        page.wait_for_function("!document.querySelector('#st-import-panel').hidden")
        codes = [row["oktmo"] for row in page.request.get(BASE + "/api/timeline/series?region=krasnodar&indicator=population_avg").json()["territories"][:2]]
        csv_content = "\ufeffОКТМО;Значение\n" + f"{codes[0]};1,5\n{codes[1]};\n"
        page.locator("#st-file").set_input_files({"name": "example.csv", "mimeType": "text/csv", "buffer": csv_content.encode()})
        page.locator("#st-custom-name").fill("Учебный индекс")
        page.locator("#st-custom-unit").fill("ед.")
        page.locator("#st-custom-source").fill("Учебный CSV пользователя")
        page.locator("#st-import").click()
        page.locator("#st-status").get_by_text("1 значений нанесено", exact=False).wait_for(timeout=30000)
        assert "2 сопоставлено" in page.locator("#st-import-issues").inner_text()
        assert "1 из 44" in page.locator("#st-coverage").inner_text()
        with page.expect_download() as item:
            page.locator("#st-csv").click()
        content = Path(item.value.path()).read_bytes().decode("utf-8-sig")
        assert codes[0] in content and "Учебный CSV пользователя" in content
        with page.expect_download() as item:
            page.locator("#st-geojson").click()
        geojson = json.loads(Path(item.value.path()).read_text(encoding="utf-8"))
        assert len(geojson["features"]) == 44
        assert next(f for f in geojson["features"] if f["properties"]["oktmo"] == codes[1])["properties"]["value"] is None
        with page.expect_download() as item:
            page.locator("#st-json").click()
        project_json = Path(item.value.path()).read_bytes()
        assert json.loads(project_json.decode("utf-8"))["project"]["custom"][codes[0]] == 1.5
        page.locator("#st-json-file").set_input_files({"name": "project.json", "mimeType": "application/json", "buffer": project_json})
        page.locator("#st-status").get_by_text("JSON проекта открыт", exact=False).wait_for(timeout=30000)
        assert page.locator("#st-source").input_value() == "custom"
        page.locator("#st-preview").click()
        page.locator("#st-print-dialog").wait_for(state="visible")
        assert "Учебный индекс" in page.locator("#st-print-meta").inner_text()
        pdf = page.pdf(print_background=True, prefer_css_page_size=True)
        assert pdf.startswith(b"%PDF") and len(pdf) > 5000
        (SHOTS / "map-layout.pdf").write_bytes(pdf)
        page.locator("#st-print-close").click()
        page.locator("#st-paper").select_option("A3")
        page.locator("#st-orientation").select_option("portrait")
        page.locator("#st-preview").click()
        a3 = page.pdf(print_background=True, prefer_css_page_size=True)
        assert a3.startswith(b"%PDF") and len(a3) > 5000
        (SHOTS / "map-layout-a3.pdf").write_bytes(a3)
        page.locator("#st-print-close").click()
        with page.expect_download() as item:
            page.locator("#st-png").click()
        image = Image.open(item.value.path()).convert("RGB")
        assert image.width > 500 and image.height > 300
        assert len(image.getcolors(maxcolors=1_000_000) or []) > 20
        image.save(SHOTS / "map-export.png")
        for width in (320, 390, 768, 1366, 1920):
            page.set_viewport_size({"width": width, "height": 900})
            for theme in ("light", "dark"):
                page.evaluate("theme => document.documentElement.setAttribute('data-theme',theme)", theme)
                page.wait_for_timeout(120)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), (width, theme)
                page.screenshot(path=str(SHOTS / f"{width}-{theme}.png"), full_page=True)
        assert not errors, errors
        browser.close()


def test_studio_education_submission_and_project_restore(monkeypatch):
    raw = os.environ.get("GEOATLAS_STUDIO_BROWSER_DATA_DIR")
    if not raw:
        pytest.skip("Set GEOATLAS_STUDIO_BROWSER_DATA_DIR for isolated Education integration")
    data_dir = Path(raw).resolve()
    assert data_dir.is_relative_to(Path(tempfile.gettempdir()).resolve()) and data_dir.name != "geoatlas_data"
    import auth_service
    import db
    import education_store
    from education_templates import TEMPLATES
    from routers.education import AssignmentSpecification
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    db.init_db()
    suffix, token = uuid.uuid4().hex[:10], secrets.token_urlsafe(32)
    with db._conn() as conn:
        now = time.time()
        teacher = conn.execute("INSERT INTO users(email,full_name,role,created_at,updated_at) VALUES (?,?,?,?,?)",
                               (f"st-teacher-{suffix}@test.invalid", "Teacher", "teacher", now, now)).lastrowid
        student = conn.execute("INSERT INTO users(email,full_name,role,created_at,updated_at) VALUES (?,?,?,?,?)",
                               (f"st-student-{suffix}@test.invalid", "Student", "student", now, now)).lastrowid
        conn.commit()
    db.create_user_session(auth_service.hash_token(token, "session"), student)
    group = education_store.create_group(teacher, "Map Studio", "География", "")
    invite = education_store.create_invite(group["id"], teacher, 1)
    education_store.join_by_invite(student, invite["token"])
    template = next(t for t in TEMPLATES if t["id"] == "studio_population_density")
    spec = {key: value for key, value in template.items() if key in AssignmentSpecification.model_fields}
    spec["max_score"] = 10
    assignment = education_store.create_assignment(group["id"], teacher, AssignmentSpecification.model_validate(spec).model_dump())
    education_store.set_assignment_status(assignment["id"], teacher, "published")
    with pytest.importorskip("playwright.sync_api").sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--enable-unsafe-swiftshader"])
        context = browser.new_context(service_workers="block")
        context.add_cookies([{"name": "geoatlas_session", "value": token, "url": BASE}])
        page = context.new_page()
        page.goto(BASE + f"/studio?assignment={assignment['id']}", wait_until="domcontentloaded")
        page.locator("#st-status").get_by_text("Карта готова.", exact=True).wait_for(timeout=30000)
        assert page.locator("#st-indicator").input_value() == "population_density"
        page.locator("#st-save").click()
        page.locator("#st-status").get_by_text("Карта сохранена", exact=False).wait_for(timeout=30000)
        project_id = int(page.url.split("project=")[1].split("&")[0])
        page.locator("#st-submit").click()
        page.locator("#st-status").get_by_text("отправлен преподавателю", exact=False).wait_for(timeout=30000)
        sent = education_store.list_submissions(student, False, assignment["id"])
        assert len(sent) == 1
        snapshot = sent[0]["snapshot"]["state"]["studio"]
        assert snapshot["indicator"] == "population_density"
        assert snapshot["snapshot"]["coverage"] == 55
        assert len(snapshot["snapshot"]["values"]) == 55
        page.goto(BASE + f"/studio?project={project_id}", wait_until="domcontentloaded")
        page.wait_for_function("window._studioReady && document.querySelector('#st-indicator').value === 'population_density'", timeout=30000)
        assert page.locator("#st-indicator").input_value() == "population_density"
        page.locator("#st-duplicate").click()
        page.locator("#st-status").get_by_text("Карта сохранена", exact=False).wait_for(timeout=30000)
        assert len(db.list_lab_projects(student)) == 2
        # Editing the duplicate cannot mutate the submitted snapshot.
        page.locator("#st-palette").select_option("orange")
        assert education_store.list_submissions(student, False, assignment["id"])[0]["snapshot"]["state"]["studio"]["colors"] == snapshot["colors"]
        context.close(); browser.close()
