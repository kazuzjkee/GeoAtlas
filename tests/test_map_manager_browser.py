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
