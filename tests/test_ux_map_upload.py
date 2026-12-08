"""Persistent Map Manager contract with synthetic Shapefile and isolated SQLite."""
from io import BytesIO
import json
import zipfile
import geopandas as gpd
from shapely.geometry import Polygon


def archive(tmp_path):
    shp=tmp_path/'districts.shp'
    gpd.GeoDataFrame({'CODE':['01','02'],'NAME':['Первый','Второй']},
        geometry=[Polygon([(38,47),(38.2,47),(38.2,47.2),(38,47.2)]),
                  Polygon([(38.2,47),(38.4,47),(38.4,47.2),(38.2,47.2)])],crs='EPSG:4326').to_file(shp,encoding='utf-8')
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w') as out:
        for part in tmp_path.glob('districts.*'):out.write(part,part.name)
    return buf.getvalue()


def test_user_map_import_publish_restart_and_visibility(client,tmp_path,monkeypatch):
    import db,map_manager,auth_service,server,secrets
    from fastapi.testclient import TestClient
    monkeypatch.setattr(db,'DATA_DIR',str(tmp_path))
    monkeypatch.setattr(db,'DB_FILE',str(tmp_path/'geoatlas.db'))
    db.init_db()
    user,_=db.upsert_pending_registration_user('map-student@example.test','Map Student','TEST',
        auth_service.hash_password('Test12345!'))
    db.mark_user_email_verified('map-student@example.test')
    token=secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token,'session'),int(user['id']))
    student_client=TestClient(server.app)
    student_client.cookies.set(server.SESSION_COOKIE_NAME,token)
    student_client.headers.update({'Sec-Fetch-Site':'same-origin'})
    response=client.post('/api/upload-map',files={'file':('synthetic.zip',archive(tmp_path),'application/zip')},
                         data={'region_name':'Тестовый регион'})
    assert response.status_code==200,response.text
    draft=response.json(); assert draft['object_count']==2 and draft['status']=='draft'
    slug,map_id=draft['slug'],draft['id']
    registry=client.get('/api/admin/user-maps')
    assert registry.status_code==200
    assert {item['id'] for item in registry.json()['builtin']}=={'rostov','krasnodar'}
    assert any(item['id']==map_id for item in registry.json()['imported'])
    assert all(item['slug']!=slug for item in client.get('/api/user-maps').json()['regions'])
    assert student_client.get(f'/map/{slug}').status_code==404
    base=f'/api/admin/user-maps/{map_id}/versions/1'
    values={'title':'Тестовый регион','name_field':'NAME','id_field':'CODE','source':'Синтетическая фикстура',
        'license':'Только тест','source_date':'2026-01-01','rights_confirmed':True,'legal_reviewed':True}
    assert client.patch(f'{base}/configure',json=values).status_code==200
    preview=client.get(f'{base}/preview')
    assert preview.status_code==200 and len(preview.json()['features'])==2
    verified=client.post(f'{base}/verify'); assert verified.status_code==200,verified.text
    assert client.post(f'{base}/publish').status_code==200
    assert student_client.get(f'/map/{slug}').status_code==200
    geometry=student_client.get(f'/api/user-maps/{slug}/geometry')
    assert geometry.status_code==200
    assert [f['properties']['name'] for f in geometry.json()['features']]==['Первый','Второй']
    manifest=json.loads((map_manager.root()/map_id/'v1'/'manifest.json').read_text())
    assert manifest['sha256']==verified.json()['sha256']
    db.init_db()  # New process reopens the same data paths.
    assert student_client.get(f'/map/{slug}').status_code==200
    assert any(item['slug']==slug for item in client.get('/api/user-maps').json()['regions'])
    assert client.post(f'/api/admin/user-maps/{map_id}/visibility',json={'status':'hidden'}).status_code==200
    assert student_client.get(f'/map/{slug}').status_code==404
    assert student_client.get(f'/api/user-maps/{slug}/geometry').status_code==404
    assert client.post(f'/api/admin/user-maps/{map_id}/visibility',json={'status':'published'}).status_code==200
    assert student_client.get(f'/map/{slug}').status_code==200
    assert client.delete(f'/api/admin/user-maps/{map_id}').status_code==409
    assert client.post(f'/api/admin/user-maps/{map_id}/visibility',json={'status':'hidden'}).status_code==200
    with db._conn() as conn:
        conn.execute("INSERT INTO lab_projects(user_id,title,region,state_json,created_at,updated_at) VALUES(?,?,?,?,1,1)",
                     (int(user['id']),'Связанный проект',slug,'{}'))
        conn.commit()
    assert client.delete(f'/api/admin/user-maps/{map_id}').status_code==409
    with db._conn() as conn:
        conn.execute("DELETE FROM lab_projects WHERE region=?",(slug,))
        conn.commit()
    assert client.delete(f'/api/admin/user-maps/{map_id}').status_code==200
    assert student_client.get(f'/map/{slug}').status_code==404


def test_user_map_rejects_unsafe_inputs(client,tmp_path,monkeypatch):
    import db
    monkeypatch.setattr(db,'DATA_DIR',str(tmp_path));monkeypatch.setattr(db,'DB_FILE',str(tmp_path/'geoatlas.db'))
    db.init_db()
    invalid={'type':'FeatureCollection','features':[{'type':'Feature','properties':{'id':'a','name':'A'},
        'geometry':{'type':'Point','coordinates':[38,47]}}]}
    response=client.post('/api/upload-map',files={'file':('bad.geojson',json.dumps(invalid).encode(),'application/geo+json')},
                         data={'region_name':'Плохой'})
    assert response.status_code==400
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w') as out:out.writestr('../escape.shp',b'unsafe')
    response=client.post('/api/upload-map',files={'file':('evil.zip',buf.getvalue(),'application/zip')},
                         data={'region_name':'Плохой'})
    assert response.status_code==400


def test_user_map_permissions_review_and_versions(client,anon_client,tmp_path,monkeypatch):
    import db
    monkeypatch.setattr(db,'DATA_DIR',str(tmp_path));monkeypatch.setattr(db,'DB_FILE',str(tmp_path/'geoatlas.db'))
    db.init_db()
    data={'type':'FeatureCollection','features':[
        {'type':'Feature','properties':{'code':'01','name':'Один'},'geometry':{'type':'Polygon',
            'coordinates':[[[38,47],[38.1,47],[38.1,47.1],[38,47.1],[38,47]]]}},
        {'type':'Feature','properties':{'code':'02','name':'Два'},'geometry':{'type':'Polygon',
            'coordinates':[[[39,47],[39.1,47],[39.1,47.1],[39,47.1],[39,47]]]}}]}
    payload=json.dumps(data,ensure_ascii=False).encode()
    url='/api/upload-map'
    args={'files':{'file':('test.geojson',payload,'application/geo+json')},'data':{'region_name':'Версионная карта'}}
    assert anon_client.post(url,**args).status_code==401
    first=client.post(url,**args); assert first.status_code==200,first.text
    item=first.json(); base=f"/api/admin/user-maps/{item['id']}/versions/1"
    values={'name_field':'name','id_field':'code','source':'Тест','license':'Только тест'}
    assert client.patch(f'{base}/configure',json=values).status_code==200
    assert client.post(f'{base}/verify').status_code==200
    assert client.post(f'{base}/publish').status_code==409  # no rights/legal confirmation
    values.update(rights_confirmed=True,legal_reviewed=True)
    assert client.patch(f'{base}/configure',json=values).status_code==200
    assert client.post(f'{base}/verify').status_code==200
    assert client.post(f'{base}/publish').status_code==200
    second=client.post(url,files=args['files'],data={**args['data'],'map_id':item['id']})
    assert second.status_code==200 and second.json()['version']==2
    assert item['slug'] in {x['slug'] for x in client.get('/api/user-maps').json()['regions']}
    assert client.get(f"/api/admin/user-maps/{item['id']}").json()['version']==2
    assert anon_client.get(f"/api/admin/user-maps/{item['id']}").status_code==401


def test_missing_shapefile_crs_requires_explicit_admin_input(client,tmp_path,monkeypatch):
    import db
    monkeypatch.setattr(db,'DATA_DIR',str(tmp_path));monkeypatch.setattr(db,'DB_FILE',str(tmp_path/'geoatlas.db'))
    db.init_db()
    archive(tmp_path)
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w') as out:
        for suffix in ('.shp','.shx','.dbf'):
            part=tmp_path/f'districts{suffix}'
            out.write(part,part.name)
    draft=client.post('/api/upload-map',files={'file':('no-prj.zip',buf.getvalue(),'application/zip')},
                      data={'region_name':'Без CRS'})
    assert draft.status_code==200,draft.text
    item=draft.json(); assert not item['crs']
    base=f"/api/admin/user-maps/{item['id']}/versions/1"
    values={'name_field':'NAME','id_field':'CODE','source':'Тест','license':'Только тест'}
    assert client.patch(f'{base}/configure',json=values).status_code==200
    assert client.get(f'{base}/preview').status_code==400
    assert client.post(f'{base}/verify').status_code==400
    assert client.get(f"/api/admin/user-maps/{item['id']}").json()['status'] == 'error'
    values['source_crs']='EPSG:4326'
    assert client.patch(f'{base}/configure',json=values).status_code==200
    assert client.get(f'{base}/preview').status_code==200
    assert client.post(f'{base}/verify').status_code==200


def test_user_map_metadata_update_and_manifest_sync(client, tmp_path, monkeypatch):
    import db
    import map_manager
    monkeypatch.setattr(db, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(db, 'DB_FILE', str(tmp_path / 'geoatlas.db'))
    db.init_db()
    draft = client.post(
        '/api/upload-map',
        files={'file': ('meta.zip', archive(tmp_path), 'application/zip')},
        data={'region_name': 'Исходный регион'},
    ).json()
    map_id = draft['id']
    base = f'/api/admin/user-maps/{map_id}/versions/1'
    values = {
        'title': 'Исходный регион',
        'name_field': 'NAME',
        'id_field': 'CODE',
        'source': 'Исходный источник',
        'license': 'CC BY 4.0',
        'source_date': '2026-01-01',
        'rights_confirmed': True,
        'legal_reviewed': True,
    }
    assert client.patch(f'{base}/configure', json=values).status_code == 200
    assert client.post(f'{base}/verify').status_code == 200
    pub = client.post(f'{base}/publish').json()
    orig_sha = pub['sha256']

    # Reject empty source/license on published region
    assert client.patch(
        f'/api/admin/user-maps/{map_id}/metadata',
        json={'title': 'Новое имя', 'source': '', 'license': 'CC BY 4.0'},
    ).status_code == 400

    upd = client.patch(
        f'/api/admin/user-maps/{map_id}/metadata',
        json={
            'title': 'Обновлённый регион',
            'description': 'Уточнённое описание',
            'source': 'Новый официальный источник',
            'license': 'ODbL 1.0',
            'source_date': '2026-06-01',
        },
    )
    assert upd.status_code == 200
    body = upd.json()
    assert body['title'] == 'Обновлённый регион'
    assert body['source'] == 'Новый официальный источник'
    assert body['sha256'] == orig_sha
    manifest = json.loads((map_manager.root() / map_id / 'v1' / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['source'] == 'Новый официальный источник'
    assert manifest['license'] == 'ODbL 1.0'
    assert manifest['sha256'] == orig_sha


def test_map_manager_samples_and_actionable_validation_messages(client, tmp_path, monkeypatch):
    from pathlib import Path
    import db

    monkeypatch.setattr(db, 'DATA_DIR', str(tmp_path))
    monkeypatch.setattr(db, 'DB_FILE', str(tmp_path / 'geoatlas.db'))
    db.init_db()

    base_dir = Path(__file__).resolve().parent.parent
    samples = [
        ('example_region.zip', 'application/zip', 'Синтетический ZIP пример'),
        ('example_region.geojson', 'application/geo+json', 'Синтетический GeoJSON пример'),
    ]
    for fname, mime, title in samples:
        sample_bytes = (base_dir / 'public' / 'samples' / fname).read_bytes()
        draft_res = client.post('/api/upload-map', files={'file': (fname, sample_bytes, mime)}, data={'region_name': title})
        assert draft_res.status_code == 200, draft_res.text
        draft = draft_res.json()
        assert draft['object_count'] == 4
        assert 'name' in draft['fields'] and 'id' in draft['fields']
        assert len(draft.get('sample_rows') or []) == 4
        assert fname in (draft.get('source_files') or []) or fname.endswith('.zip')
        base = f"/api/admin/user-maps/{draft['id']}/versions/1"
        cfg = client.patch(f'{base}/configure', json={
            'title': title, 'name_field': 'name', 'id_field': 'id',
            'source': 'Синтетический пример GeoAtlas', 'license': 'CC0 / Учебный пример',
            'rights_confirmed': True, 'legal_reviewed': True,
        })
        assert cfg.status_code == 200, cfg.text
        prv = client.get(f'{base}/preview')
        assert prv.status_code == 200
        prv_json = prv.json()
        assert len(prv_json['features']) == 4
        assert len(prv_json.get('bbox') or []) == 4
        assert client.post(f'{base}/verify').status_code == 200
        assert client.post(f'{base}/publish').status_code == 200

    # 1. Missing .dbf mentions exact <stem>.dbf
    archive(tmp_path)
    buf = BytesIO()
    with zipfile.ZipFile(buf, 'w') as out:
        for ext in ('.shp', '.shx', '.prj'):
            out.write(tmp_path / f'districts{ext}', f'districts{ext}')
    no_dbf = client.post('/api/upload-map', files={'file': ('nodbf.zip', buf.getvalue(), 'application/zip')}, data={'region_name': 'Без DBF'})
    assert no_dbf.status_code == 400
    assert 'districts.dbf' in no_dbf.json()['detail']
    assert 'temp' not in no_dbf.json()['detail'].lower() and 'traceback' not in no_dbf.json()['detail'].lower()

    # 2. Mismatched stems
    buf_mismatch = BytesIO()
    with zipfile.ZipFile(buf_mismatch, 'w') as out:
        out.write(tmp_path / 'districts.shp', 'districts.shp')
        out.write(tmp_path / 'districts.shx', 'regions.shx')
        out.write(tmp_path / 'districts.dbf', 'data.dbf')
    mismatch = client.post('/api/upload-map', files={'file': ('mismatch.zip', buf_mismatch.getvalue(), 'application/zip')}, data={'region_name': 'Разные имена'})
    assert mismatch.status_code == 400
    assert 'одинаковое базовое имя' in mismatch.json()['detail']

    # 3. Nested folder in ZIP explicitly rejected
    buf_nested = BytesIO()
    with zipfile.ZipFile(buf_nested, 'w') as out:
        out.write(tmp_path / 'districts.shp', 'nested/districts.shp')
        out.write(tmp_path / 'districts.shx', 'nested/districts.shx')
        out.write(tmp_path / 'districts.dbf', 'nested/districts.dbf')
    nested = client.post('/api/upload-map', files={'file': ('nested.zip', buf_nested.getvalue(), 'application/zip')}, data={'region_name': 'С папкой'})
    assert nested.status_code == 400
    assert 'Вложенные папки в ZIP не поддерживаются' in nested.json()['detail']

    # 4. Multiple .shp layers explicitly rejected
    buf_multi = BytesIO()
    with zipfile.ZipFile(buf_multi, 'w') as out:
        for stem in ('layer_a', 'layer_b'):
            for ext in ('.shp', '.shx', '.dbf'):
                out.write(tmp_path / f'districts{ext}', f'{stem}{ext}')
    multi = client.post('/api/upload-map', files={'file': ('multi.zip', buf_multi.getvalue(), 'application/zip')}, data={'region_name': 'Два слоя'})
    assert multi.status_code == 400
    assert 'несколько полигональных слоёв' in multi.json()['detail']

    # 5. Duplicate ID attribute error mentions the selected column
    dup_gj = {
        'type': 'FeatureCollection',
        'features': [
            {'type': 'Feature', 'properties': {'code': 'SAME', 'title': 'Один'}, 'geometry': {'type': 'Polygon', 'coordinates': [[[40, 46], [40.1, 46], [40.1, 46.1], [40, 46.1], [40, 46]]]}},
            {'type': 'Feature', 'properties': {'code': 'SAME', 'title': 'Два'}, 'geometry': {'type': 'Polygon', 'coordinates': [[[40.2, 46], [40.3, 46], [40.3, 46.1], [40.2, 46.1], [40.2, 46]]]}},
        ],
    }
    dup_res = client.post('/api/upload-map', files={'file': ('dup.geojson', json.dumps(dup_gj).encode(), 'application/geo+json')}, data={'region_name': 'Дубли ID'})
    assert dup_res.status_code == 200
    dup_id = dup_res.json()['id']
    assert client.patch(f'/api/admin/user-maps/{dup_id}/versions/1/configure', json={
        'name_field': 'title', 'id_field': 'code', 'source': 'Тест', 'license': 'Тест'
    }).status_code == 200
    ver_dup = client.post(f'/api/admin/user-maps/{dup_id}/versions/1/verify')
    assert ver_dup.status_code == 400
    assert 'code' in ver_dup.json()['detail'] and 'повторяющиеся' in ver_dup.json()['detail']
