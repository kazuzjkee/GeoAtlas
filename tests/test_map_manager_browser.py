"""Opt-in Map Manager wizard acceptance on an isolated local Uvicorn instance."""
import os
import base64
from io import BytesIO
from pathlib import Path
import zipfile
from uuid import uuid4

import pytest

BASE = os.environ.get("GEOATLAS_BROWSER_URL", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE.startswith(("http://127.0.0.1:", "http://localhost:")),
                                reason="Set GEOATLAS_BROWSER_URL to an isolated local server")


def test_admin_import_wizard_and_published_map(tmp_path):
    from playwright.sync_api import sync_playwright
    import geopandas as gpd
    from shapely.geometry import Polygon

    title = f'Синтетическая карта QA {uuid4().hex[:8]}'
    shp = tmp_path / "districts.shp"
    gpd.GeoDataFrame({"CODE": ["01", "02"], "NAME": ["Первый", "Второй"]},
        geometry=[Polygon([(38,47),(38.2,47),(38.2,47.2),(38,47.2)]),
                  Polygon([(38.2,47),(38.4,47),(38.4,47.2),(38.2,47.2)])],
        crs="EPSG:4326").to_file(shp, encoding="utf-8")
    archive=BytesIO()
    with zipfile.ZipFile(archive,"w") as out:
        for part in tmp_path.glob("districts.*"): out.write(part,part.name)

    with sync_playwright() as p:
        browser=p.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL","chrome"),headless=True)
        context=browser.new_context(viewport={"width":1366,"height":900},
                                    extra_http_headers={"Authorization":"Basic "+base64.b64encode(b'admin:admin').decode()},
                                    service_workers="block")
        page=context.new_page(); errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(BASE+'/admin',wait_until='domcontentloaded')
        page.evaluate("switchAdminTab('tab-maps')")
        page.locator('#upload-region-name').fill(title)
        page.locator('#map-file-input').set_input_files({"name":"districts.zip","mimeType":"application/zip",
                                                       "buffer":archive.getvalue()})
        page.locator('#btn-upload-map').click()
        page.locator('#mm-wizard').wait_for(state='visible')
        page.locator('#mm-name-field').select_option('NAME')
        page.locator('#mm-id-field').select_option('CODE')
        page.locator('#mm-source').fill('Синтетическая фикстура')
        page.locator('#mm-license').fill('Только тест')
        page.locator('#mm-configure').click()
        page.locator('#mm-preview-panel').wait_for(state='visible')
        page.locator('#mm-preview-map .leaflet-interactive').first.wait_for()
        for width in (320,390,768,1366):
            page.set_viewport_size({"width":width,"height":900})
            assert page.evaluate('document.documentElement.scrollWidth-window.innerWidth') <= 3
        page.set_viewport_size({"width":1366,"height":900})
        art=Path(os.environ.get('GEOATLAS_MAP_MANAGER_ART_DIR') or tmp_path)
        art.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(art/'map-manager-wizard.png'),full_page=True)
        page.locator('#mm-verify').click()
        page.locator('#mm-publish-panel').wait_for(state='visible')
        page.locator('#mm-rights').check(); page.locator('#mm-legal').check()
        page.locator('#mm-publish').click()
        page.get_by_text('Карта опубликована:',exact=False).wait_for()
        slug=page.locator('#mm-message').inner_text().split('/map/')[-1].strip()
        assert slug.startswith('map-')
        page.goto(BASE+'/',wait_until='domcontentloaded')
        page.locator(f'#regionsGrid a[href="/map/{slug}"]').wait_for()
        page.goto(BASE+'/map/'+slug,wait_until='domcontentloaded')
        page.locator('#um-map .leaflet-interactive').first.wait_for()
        assert page.locator('#um-practicum').is_visible()
        page.locator('#um-practicum').click()
        assert 'Найдите на карте' in page.locator('#um-target').inner_text()
        for width in (320,390,768,1366,1920):
            page.set_viewport_size({"width":width,"height":900})
            assert page.evaluate('document.documentElement.scrollWidth-window.innerWidth') <= 3
        for theme in ('light','dark'):
            page.evaluate('(theme)=>document.documentElement.dataset.theme=theme',theme)
            assert page.locator('#um-map .leaflet-interactive').count()==2
        assert not errors,errors
        page.screenshot(path=str(art/'map-manager-published.png'),full_page=True)
        page.goto(BASE+'/admin',wait_until='domcontentloaded')
        page.evaluate("switchAdminTab('tab-maps')")
        row=page.locator('#maps-table-body tr').filter(has_text=title)
        row.wait_for()
        row.get_by_role('button',name='Метаданные').click()
        page.locator('#mm-edit-description').fill('Проверенная тестовая версия')
        page.locator('#mm-meta-save').click()
        page.get_by_text('Проверенная тестовая версия').first.wait_for()
        row=page.locator('#maps-table-body tr').filter(has_text=title)
        with page.expect_file_chooser() as chooser:
            row.get_by_role('button',name='Новая версия').click()
        chooser.value.set_files({'name':'districts.zip','mimeType':'application/zip','buffer':archive.getvalue()})
        page.locator('#btn-upload-map').click()
        page.get_by_text('Структура считана.',exact=False).wait_for()
        page.locator('#mm-name-field').select_option('NAME')
        page.locator('#mm-id-field').select_option('CODE')
        page.locator('#mm-source').fill('Синтетическая фикстура')
        page.locator('#mm-license').fill('Только тест')
        page.locator('#mm-configure').click()
        page.locator('#mm-preview-panel').wait_for(state='visible')
        page.locator('#mm-verify').click()
        page.locator('#mm-rights').check(); page.locator('#mm-legal').check()
        page.locator('#mm-publish').click()
        page.get_by_text('Карта опубликована:',exact=False).wait_for()
        row=page.locator('#maps-table-body tr').filter(has_text=title)
        row.get_by_role('button',name='Скрыть').click()
        row.get_by_role('button',name='Показать').wait_for()
        assert page.request.get(BASE+'/map/'+slug).status == 404
        row.get_by_role('button',name='Показать').click()
        row.get_by_role('button',name='Скрыть').wait_for()
        row.get_by_role('button',name='Скрыть').click()
        row.get_by_role('button',name='Удалить',exact=True).wait_for()
        page.once('dialog',lambda dialog:dialog.accept())
        row.get_by_role('button',name='Удалить',exact=True).click()
        row.wait_for(state='detached')
        assert page.request.get(BASE+'/map/'+slug).status == 404
        browser.close()


def test_map_manager_317_wizard_guides_samples_errors_and_themes(tmp_path):
    from playwright.sync_api import sync_playwright
    import geopandas as gpd
    from shapely.geometry import Polygon

    root_dir = Path(__file__).resolve().parent.parent
    art = Path(os.environ.get('GEOATLAS_MAP_MANAGER_ART_DIR') or tmp_path)
    art.mkdir(parents=True, exist_ok=True)

    # Bad archive missing .dbf for live validation error UX test
    shp = tmp_path / "districts.shp"
    gpd.GeoDataFrame(
        {"CODE": ["01", "02"], "NAME": ["Первый", "Второй"]},
        geometry=[Polygon([(38, 47), (38.2, 47), (38.2, 47.2), (38, 47.2)]),
                  Polygon([(38.2, 47), (38.4, 47), (38.4, 47.2), (38.2, 47.2)])],
        crs="EPSG:4326",
    ).to_file(shp, encoding="utf-8")
    bad_buf = BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as out:
        for ext in (".shp", ".shx", ".prj"):
            out.write(tmp_path / f"districts{ext}", f"districts{ext}")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        context = browser.new_context(
            viewport={"width": 1366, "height": 900},
            extra_http_headers={"Authorization": "Basic " + base64.b64encode(b"admin:admin").decode()},
            service_workers="block",
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        # Samples downloadable directly
        for sample_name in ("example_region.zip", "example_region.geojson"):
            resp = page.request.get(f"{BASE}/public/samples/{sample_name}")
            assert resp.status == 200, sample_name

        page.goto(BASE + "/admin", wait_until="domcontentloaded")
        page.evaluate("switchAdminTab('tab-maps')")
        page.locator("#map-upload-section").wait_for(state="visible")

        # Verify Step 1 heading, guides, QGIS accordion, sample links, hidden raw file input accessibility
        section_text = page.locator("#map-upload-section").inner_text()
        assert "Импорт географических данных" in section_text
        assert "stavropol.zip" in section_text and "GeoJSON" in section_text
        assert page.locator("#mm-sample-zip").is_visible()
        assert page.locator("#mm-sample-geojson").is_visible()
        page.locator("#mm-qgis-guide summary").click()
        assert page.locator("#mm-qgis-guide .mm-qgis-steps li").count() == 9

        # Native file input is keyboard-accessible but visually tucked away (1x1 clip)
        box = page.locator("#map-file-input").bounding_box()
        assert box is not None and box["width"] <= 2 and box["height"] <= 2

        # Step 1 screenshot (light theme)
        page.screenshot(path=str(art / "mm317_step1_upload_light.png"), full_page=True)

        # Validation error UX for missing .dbf
        page.locator("#upload-region-name").fill("Проверка ошибки ZIP")
        page.locator("#map-file-input").set_input_files({
            "name": "bad_nodbf.zip", "mimeType": "application/zip", "buffer": bad_buf.getvalue()
        })
        assert page.locator("#mm-replace-file").is_visible()
        assert page.locator("#mm-clear-file").is_visible()
        page.locator("#btn-upload-map").click()
        page.locator("#mm-message.mm-alert-error").wait_for(state="visible")
        assert "districts.dbf" in page.locator("#mm-message").inner_text()

        # Test GeoJSON sample draft upload -> configure -> reset -> clean ZIP sample upload
        gj_bytes = (root_dir / "public" / "samples" / "example_region.geojson").read_bytes()
        page.locator("#upload-region-name").fill(f"GeoJSON Пример {uuid4().hex[:6]}")
        page.locator("#map-file-input").set_input_files({
            "name": "example_region.geojson", "mimeType": "application/geo+json", "buffer": gj_bytes
        })
        page.locator("#btn-upload-map").click()
        page.locator("#mm-wizard").wait_for(state="visible")
        assert page.locator("#mm-attr-preview-body tr").count() == 4
        page.locator("#mm-reset-btn").click()
        assert page.locator("#mm-wizard").is_hidden()

        # Full 5-step flow on ZIP sample capturing screenshots of steps 2..5 + registry
        zip_title = f"Учебный округ 3.1.7 {uuid4().hex[:6]}"
        zip_bytes = (root_dir / "public" / "samples" / "example_region.zip").read_bytes()
        page.locator("#upload-region-name").fill(zip_title)
        page.locator("#map-file-input").set_input_files({
            "name": "example_region.zip", "mimeType": "application/zip", "buffer": zip_bytes
        })
        page.locator("#btn-upload-map").click()
        page.locator("#mm-wizard").wait_for(state="visible")
        assert page.locator("#mm-structure-cards .mm-kpi-item").count() >= 5
        assert page.locator("#mm-structure-files .mm-file-chip").count() == 5
        page.screenshot(path=str(art / "mm317_step2_3_structure_attrs.png"), full_page=True)

        page.locator("#mm-name-field").select_option("name")
        page.locator("#mm-id-field").select_option("id")
        page.locator("#mm-source").fill("Синтетический пример GeoAtlas")
        page.locator("#mm-license").fill("CC0 / Учебный пример")
        page.locator("#mm-configure").click()
        page.locator("#mm-preview-panel").wait_for(state="visible")
        page.locator("#mm-preview-map .leaflet-interactive").first.wait_for()
        page.wait_for_timeout(350)
        page.locator("#mm-preview-map .leaflet-interactive").first.click()
        assert "Выбран:" in page.locator("#mm-preview-selected").inner_text()
        page.screenshot(path=str(art / "mm317_step4_preview.png"), full_page=True)

        page.locator("#mm-verify").click()
        page.locator("#mm-publish-panel").wait_for(state="visible")
        page.screenshot(path=str(art / "mm317_step5_publish.png"), full_page=True)

        page.locator("#mm-rights").check()
        page.locator("#mm-legal").check()
        page.locator("#mm-publish").click()
        page.get_by_text("Карта опубликована:", exact=False).wait_for()

        # Verify Region Registry built-in protection & visual distinction
        builtin_row = page.locator("#maps-table-body tr.mm-row-builtin").first
        assert builtin_row.is_visible()
        assert builtin_row.get_by_role("button", name="Удалить").count() == 0
        imported_row = page.locator("#maps-table-body tr").filter(has_text=zip_title)
        imported_row.wait_for(state="visible")
        page.screenshot(path=str(art / "mm317_registry_light.png"), full_page=True)

        # Dark theme + responsive checks across 390, 768, 1366, 1920, 2560 px
        for theme in ("light", "dark"):
            page.evaluate("t => document.documentElement.dataset.theme = t", theme)
            page.wait_for_timeout(250)
            for width in (390, 768, 1366, 1920, 2560):
                page.set_viewport_size({"width": width, "height": 900})
                overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 3, (theme, width, overflow)
                if theme == "dark" and width == 1366:
                    page.screenshot(path=str(art / "mm317_wizard_dark_1366.png"), full_page=True)

        # Cleanup imported synthetic map cleanly via UI Hide + Delete
        page.set_viewport_size({"width": 1366, "height": 900})
        imported_row.get_by_role("button", name="Скрыть").click()
        imported_row.get_by_role("button", name="Удалить", exact=True).wait_for()
        page.once("dialog", lambda d: d.accept())
        imported_row.get_by_role("button", name="Удалить", exact=True).click()
        imported_row.wait_for(state="detached")
        assert not errors, errors
        browser.close()
