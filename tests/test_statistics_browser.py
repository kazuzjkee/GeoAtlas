"""Opt-in statistics acceptance through the UI on a disposable local GeoAtlas instance."""
import csv
import os
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest

from tests.test_ux_32_browser import BASE, _launch_browser, _seed_users_and_sessions

pytestmark = pytest.mark.skipif(
    not BASE.startswith(("http://127.0.0.1:", "http://localhost:")) or not os.getenv("GEOATLAS_UX32_DATA_DIR"),
    reason="Set GEOATLAS_BROWSER_URL and GEOATLAS_UX32_DATA_DIR for a disposable local browser instance",
)
SHOTS = Path(tempfile.gettempdir()) / "geoatlas34-shots"


@pytest.fixture
def people(monkeypatch):
    from playwright.sync_api import sync_playwright
    import server

    seeded = _seed_users_and_sessions(monkeypatch)
    SHOTS.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        browser = _launch_browser(pw)
        errors = []

        def page_for(role, theme):
            context = browser.new_context(viewport={"width": 1366, "height": 900}, color_scheme=theme,
                                          service_workers="block", accept_downloads=True)
            context.add_cookies([{"name": server.SESSION_COOKIE_NAME, "value": seeded[role][1], "url": BASE}])
            page = context.new_page()
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            return page

        admin, student = page_for("admin", "light"), page_for("student", "dark")
        admin.goto(BASE + "/admin", wait_until="domcontentloaded")
        admin.locator("#tab-home-overview").wait_for()
        yield admin, student
        browser.close()
        assert not errors, errors


def snapshot(page, name):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), name
    page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=True)


def sheet(tmp_path, code, new_version):
    rows = [["oktmo", "year", "balance"], [code, 2023, 0], [code, 2024, 17 if new_version else -12]]
    if new_version:
        from openpyxl import Workbook

        book = Workbook()
        for row in rows:
            book.active.append(row)
        path = tmp_path / "synthetic.xlsx"
        book.save(path)
    else:
        path = tmp_path / "synthetic.csv"
        with path.open("w", newline="", encoding="utf-8-sig") as file:
            csv.writer(file, delimiter=";").writerows(rows)
    return path


def wizard(page, path, title, region="rostov", *, update=False, correct=False):
    from playwright.sync_api import expect

    def click(name):
        page.locator("#stat-" + name).click()

    def fill(name, value):
        page.locator("#stat-" + name).fill(value)

    def capture(step):
        expect(page.locator("#stat-step")).to_contain_text(f"{step} из 7")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), step
        if correct:
            snapshot(page, f"step-{step}")
        elif update and step in (3, 6, 7):
            snapshot(page, f"mobile-dark-{step}")

    rows = page.locator("#stat-registry tr").filter(has_text=title)
    row = rows.filter(has_text="Опубликован")
    if update:
        row.locator("[data-update]").click()
    else:
        click("new")
        page.locator("#stat-region").select_option(region)
    if correct:
        page.locator("#stat-guide summary").click()
        for ext in ("csv", "xlsx"):
            filename = "statistics_template." + ext
            with page.expect_download() as download:
                page.locator(f'#stat-guide a[download="{filename}"]').last.click()
            assert download.value.suggested_filename == filename
            assert download.value.path().stat().st_size > 30
    page.locator("#stat-file").set_input_files(path)
    capture(1)
    click("next")
    page.locator("#stat-id").select_option("oktmo")
    page.locator("#stat-year").select_option("year")
    page.locator("#stat-field").select_option("balance")
    capture(2)
    click("next")
    if not update:
        fill("title", title)
    for name, value in {
        "name": "Учебная фикстура", "author": "Тест GeoAtlas", "url": "https://example.test/fixture",
        "dataset": title, "received": "2025-01-03", "period": "2023–2024", "terms": "Только в тесте",
        "license": "Синтетический тест", "limitations": "Не использовать как статистику",
    }.items():
        fill("source-" + name, value)
    page.locator("#stat-rights").check()
    fill("code-0", "balance")
    fill("name-0", title)
    fill("unit-0", "ед.")
    fill("method-0", "Синтетический баланс, одинаковая методика обоих лет")
    page.locator("#stat-comparable-0").check()
    capture(3)
    click("next")
    expect(page.locator("#stat-step")).to_contain_text("4 из 7")
    if correct:
        manual = page.locator("select.stat-manual").first
        manual.wait_for()
        expect(manual).to_have_value("")
        capture(4)
        click("next")
        expect(page.locator("#stat-report")).to_contain_text("99999999")
        expect(page.locator("#stat-next")).to_be_disabled()
        snapshot(page, "invalid-code")
        click("back")
        manual.select_option("60601000")
    click("next")
    expect(page.locator("#stat-report")).to_contain_text("Ошибок 0")
    capture(5)
    click("next")
    page.locator("#stat-map .leaflet-interactive").first.wait_for()
    expect(page.locator("#stat-legend")).to_contain_text("ед.")
    expect(page.locator("#stat-period")).to_have_count(1)
    page.locator("#stat-period").select_option("2023")
    expect(page.locator("#stat-legend")).to_contain_text("0 ед.")
    page.locator("#stat-period").select_option("2024")
    expect(page.locator("#stat-legend")).to_contain_text("17 ед." if update else "-12 ед.")
    capture(6)
    click("next")
    expect(page.locator("#stat-content h4").filter(has_text=title)).to_have_count(1)
    if update:
        expect(page.locator("#stat-content")).to_contain_text("изменено 1")
        page.locator("#stat-confirm").check()
    capture(7)
    click("publish")
    expect(page.locator("#stat-publish")).to_be_hidden()
    expect(row).to_have_count(1)
    if update:
        expect(rows.filter(has_text="Архивирован")).to_have_count(1)
    return row


def select_indicator(page, selector, title):
    option = page.locator(selector + " option").filter(has_text=title)
    option.wait_for(state="attached")
    value = option.get_attribute("value")
    page.locator(selector).select_option(value)
    return value


def download_rows(page, selector):
    with page.expect_download() as download:
        page.locator(selector).click()
    with download.value.path().open(encoding="utf-8-sig", newline="") as file:
        return list(csv.reader(file, delimiter=";"))


def test_publish_csv_update_xlsx_and_view_as_student(people, tmp_path):
    from playwright.sync_api import expect

    admin, student = people
    title = "Тест баланса " + uuid4().hex[:8]
    admin.locator("[data-tab=tab-statistics]").click()
    admin.locator("#stat-registry details").first.wait_for()
    wizard(admin, sheet(tmp_path, "99999999", False), title, correct=True)
    student.goto(BASE + "/map/rostov?passport=60601000", wait_until="domcontentloaded")
    extra = student.locator(".passport-extra")
    expect(extra).to_contain_text(title, timeout=30000)
    extra.locator("input").fill(title)
    metric = extra.locator("details p").filter(has_text=title)
    expect(metric).to_be_visible()
    expect(metric).to_contain_text("-12")
    expect(metric).to_contain_text("Учебная фикстура")
    snapshot(student, "passport")

    student.goto(BASE + "/analytics", wait_until="domcontentloaded")
    key = select_indicator(student, "#hist-indicator", title)
    expect(student.locator("#hist-status-badges")).to_contain_text("2023–2024")
    expect(student.locator("#hist-status-badges")).to_contain_text("54 МО")
    student.locator("#hist-map .leaflet-interactive").first.wait_for()
    snapshot(student, "analytics")

    student.goto(BASE + "/studio", wait_until="domcontentloaded")
    expect(student.locator("#st-status")).to_contain_text("Карта готова", timeout=30000)
    assert select_indicator(student, "#st-indicator", title) == key
    expect(student.locator("#st-data-meta")).to_contain_text(title)
    expect(student.locator("#st-coverage")).to_contain_text("1 из 55")
    expect(student.locator('#st-method option[value="symbols"]')).to_be_disabled()
    expect(student.locator("#st-year")).to_have_value("2024")
    rows = download_rows(student, "#st-csv")
    assert float(next(row[5] for row in rows if row[1] == "60601000")) == -12
    snapshot(student, "studio")

    student.goto(BASE + "/timeline", wait_until="domcontentloaded")
    assert select_indicator(student, "#tl-indicator", title) == key
    expect(student.locator("#tl-legend")).to_contain_text(title, timeout=30000)
    expect(student.locator("#tl-year option")).to_have_text(["2023", "2024"])
    rows = download_rows(student, "#tl-csv")
    assert {row[4]: float(row[5]) for row in rows if row[1] == "60601000"} == {"2023": 0, "2024": -12}
    snapshot(student, "timeline")

    admin.emulate_media(color_scheme="dark")
    admin.set_viewport_size({"width": 390, "height": 844})
    expect(admin.locator("html")).to_have_attribute("data-theme", "dark")
    row = wizard(admin, sheet(tmp_path, "60601000", True), title, update=True)
    row.locator("[data-details]").click()
    expect(admin.locator("#stat-history h3")).to_contain_text(title)
    snapshot(admin, "history-mobile")
    current = row.locator("[data-details]").get_attribute("data-details")
    # Headless tabs may both retain focus. Exercise the normal focus handler.
    student.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(student.locator("#tl-source")).to_contain_text("№ " + current)
    student.reload(wait_until="domcontentloaded")
    assert select_indicator(student, "#tl-indicator", title) == key
    expect(student.locator("#tl-legend")).to_contain_text(title, timeout=30000)
    rows = download_rows(student, "#tl-csv")
    assert {row[4]: float(row[5]) for row in rows if row[1] == "60601000"} == {"2023": 0, "2024": 17}

    registry = admin.locator("#stat-registry")
    admin.locator("#stat-state").select_option("archived")
    expect(row).to_have_count(0)
    admin.locator("#stat-view").select_option("indicators")
    expect(registry).to_contain_text(key)
    admin.locator("#stat-view").select_option("sources")
    expect(registry).to_contain_text("Учебная фикстура")
    archive = registry.locator("tr").filter(has_text=title).filter(has_text="Архивирован")
    previous = archive.locator("[data-details]").get_attribute("data-details")
    archive.locator("[data-details]").click()
    expect(admin.locator("#stat-history h3")).to_contain_text("Архивирован")
    admin.locator("#stat-compare").click()
    expect(admin.locator("#stat-history")).to_contain_text("изменено 1")
    snapshot(admin, "rollback")
    admin.once("dialog", lambda dialog: dialog.accept())
    admin.locator("#stat-restore").click()
    expect(row.locator("[data-details]")).to_have_attribute("data-details", previous)
    student.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(student.locator("#tl-source")).to_contain_text("№ " + previous)
    rows = download_rows(student, "#tl-csv")
    assert {row[4]: float(row[5]) for row in rows if row[1] == "60601000"} == {"2023": 0, "2024": -12}


def test_statistics_for_map_manager_region(people, tmp_path):
    from playwright.sync_api import expect

    admin, student = people
    title = "Учебный регион " + uuid4().hex[:8]
    admin.locator("[data-tab=tab-maps]").click()
    admin.locator("#upload-region-name").fill(title)
    admin.locator("#map-file-input").set_input_files(Path(__file__).parents[1] / "public/samples/example_region.geojson")
    admin.locator("#btn-upload-map").click()
    admin.locator("#mm-name-field").select_option("name")
    admin.locator("#mm-id-field").select_option("id")
    admin.locator("#mm-source").fill("Синтетическая карта GeoAtlas")
    admin.locator("#mm-license").fill("Только тест")
    admin.locator("#mm-configure").click()
    admin.locator("#mm-preview-map .leaflet-interactive").first.wait_for()
    admin.locator("#mm-verify").click()
    admin.locator("#mm-rights").check()
    admin.locator("#mm-legal").check()
    admin.locator("#mm-publish").click()
    expect(admin.locator("#mm-message")).to_contain_text("Карта опубликована")
    slug = admin.locator("#mm-message").inner_text().split("/map/")[-1].strip()
    assert slug.startswith("map-")
    admin.locator("[data-tab=tab-statistics]").click()
    admin.locator(f'#stat-filter option[value="{slug}"]').wait_for(state="attached")
    wizard(admin, sheet(tmp_path, "EDU-01", False), title, slug)
    student.goto(BASE + "/map/" + slug, wait_until="domcontentloaded")
    student.locator("#um-map .leaflet-interactive").first.click()
    expect(student.locator("#um-stats")).to_contain_text(title)
    expect(student.locator("#um-stats")).to_contain_text("-12")
    snapshot(student, "manager-map")
