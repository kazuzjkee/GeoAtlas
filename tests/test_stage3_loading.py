import hashlib
import gzip
import json
import re
from pathlib import Path

import pytest


MAPS = Path(__file__).resolve().parents[1] / "public" / "maps"


@pytest.mark.parametrize("region,count", [("rostov", 55), ("krasnodar", 44)])
def test_geometry_is_shared_and_conditional_requests_work(anon_client, region, count):
    geometry = anon_client.get(f"/api/analytics/geometry?region={region}")
    assert geometry.status_code == 200
    assert geometry.headers["cache-control"].startswith("public,")
    assert len(geometry.json()["features"]) == count
    etag = geometry.headers["etag"]
    unchanged = anon_client.get(f"/api/analytics/geometry?region={region}",
                                headers={"If-None-Match": etag})
    assert unchanged.status_code == 304
    assert unchanged.content == b""

    historical = anon_client.get(f"/api/analytics/historical?region={region}&include_geometry=false")
    land_cover = anon_client.get(f"/api/analytics/land-cover?region={region}&include_geometry=false")
    assert historical.status_code == land_cover.status_code == 200
    assert historical.json()["features"] == land_cover.json()["features"] == []
    assert set(historical.json()["territories"]) == set(land_cover.json()["territories"])
    assert len(historical.content) < len(anon_client.get(f"/api/analytics/historical?region={region}").content)


@pytest.mark.parametrize("region", ["rostov", "krasnodar", "russia"])
def test_generated_map_defers_full_secondary_layers_and_puzzle(region):
    html = (MAPS / f"{region}_quiz_map.html").read_text(encoding="utf-8")
    assert 'src="/public/map-resources.js?v=' in html
    assert html.count("GeoAtlasResources.deferLayer(") == 2
    assert "const EMBEDDED_PUZZLE_DATA" not in html
    assert "const REGION_OUTLINE_GEOJSON" not in html
    names = re.findall(r'"/public/maps/([^"/]+\.geojson)"', html)
    assert len(names) == 2
    layers = re.findall(r'GeoAtlasResources\.deferLayer\(\s*[^,]+,\s*(geo_json_[a-f0-9]+),', html)
    assert len(layers) == 2
    for layer in layers:
        assert bool(re.search(rf'\b{layer}\.addTo\(map_[a-f0-9]+\)', html)) == (region != "russia")
    for name in names:
        path = MAPS / f"{name}.gz"
        content = gzip.decompress(path.read_bytes())
        assert hashlib.sha256(content).hexdigest()[:16] in name
        assert json.loads(content)["type"] == "FeatureCollection"


def test_versioned_map_geometry_is_compressed_and_revalidates(anon_client, student_client):
    html = (MAPS / "rostov_quiz_map.html").read_text(encoding="utf-8")
    name = re.findall(r'"/public/maps/([^"/]+\.geojson)"', html)[0]
    url = f"/public/maps/{name}"
    assert anon_client.get(url).status_code == 401
    response = student_client.get(url, headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers["content-encoding"] == "gzip"
    assert response.headers["cache-control"].endswith("immutable")
    assert {part.strip() for part in response.headers["vary"].split(",")} >= {"Accept-Encoding", "Cookie"}
    assert json.loads(response.content)["type"] == "FeatureCollection"
    unchanged = student_client.get(url, headers={"If-None-Match": response.headers["etag"]})
    assert unchanged.status_code == 304
    assert unchanged.content == b""


def test_puzzle_geometry_loads_separately_and_requires_login(anon_client, student_client):
    url = "/api/region/rostov/puzzle"
    assert anon_client.get(url).status_code == 401
    response = student_client.get(url)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert len(response.json()["puzzle_data"]) == 55
    assert response.json()["outline_geojson"]


def test_dashboard_uses_explicit_region_and_one_mastery_threshold(student_client):
    import db
    import uuid

    email = student_client.get('/api/student/dashboard').json()['student']['email']
    for region, accuracy in ((None, 99), ('rostov', 80), ('krasnodar', 79)):
        assert db.save_result({
            'submission_id': f'stage3-{uuid.uuid4()}', 'email': email,
            'quiz_type': 'center', 'region': region, 'mode': 'center',
            'score': accuracy, 'max_score': 100, 'accuracy': accuracy,
            'verification_status': 'practice_unverified',
        })['status'] == 'ok'
    dashboard = student_client.get('/api/student/dashboard').json()
    assert dashboard['regions']['rostov']['tests_count'] == 1
    assert dashboard['regions']['rostov']['mastered'] is True
    assert dashboard['regions']['rostov']['status'] == 'Освоено'
    assert dashboard['regions']['krasnodar']['tests_count'] == 1
    assert dashboard['regions']['krasnodar']['mastered'] is False
    assert dashboard['stats']['mastery_threshold_pct'] == 80
    assert dashboard['stats']['result_categories']['practice_unverified'] >= 3
    if 'russia' in dashboard['regions']:
        assert dashboard['regions']['russia']['tests_count'] == 0
    assert any(item['region'] is None for item in dashboard['recent_history'])


def test_result_query_filters_and_paginates_in_sql():
    import db
    import uuid

    email = f'stage3-{uuid.uuid4()}@example.test'
    for score in range(3):
        db.save_result({'submission_id': f'stage3-{uuid.uuid4()}', 'email': email,
                        'score': score, 'accuracy': score, 'max_score': 3})
    assert len(db.load_results(email=email)) == 3
    assert len(db.load_results(emails=[email], limit=2)) == 2
    assert len(db.load_results(emails=[email], limit=2, offset=2)) == 1
    assert db.load_results(emails=['nobody@example.test']) == []
    with db._conn() as conn:
        plan = conn.execute('EXPLAIN QUERY PLAN SELECT * FROM results WHERE lower(email) = ?', (email,)).fetchall()
    assert any('idx_results_email_normalized' in str(tuple(row)) for row in plan)


def test_admin_results_pagination_keeps_access_boundary(client, student_client):
    assert student_client.get('/api/admin/results?limit=1').status_code == 403
    first = client.get('/api/admin/results?limit=1&offset=0')
    assert first.status_code == 200 and len(first.json()) <= 1
    second = client.get('/api/admin/results?limit=1&offset=1')
    assert second.status_code == 200 and len(second.json()) <= 1
    if first.json() and second.json():
        assert first.json()[0]['submission_id'] != second.json()[0]['submission_id']


def test_result_region_migration_is_repeatable_and_preserves_old_rows(tmp_path, monkeypatch):
    import db
    import sqlite3

    database = tmp_path / 'old.sqlite'
    with sqlite3.connect(database) as conn:
        conn.execute('CREATE TABLE results (submission_id TEXT PRIMARY KEY, email TEXT, teacher_id TEXT, '
                     'session_id TEXT, exam_token TEXT, created_at REAL)')
        conn.execute("INSERT INTO results VALUES ('old-attempt', 'old@example.test', '', '', '', 1)")
    monkeypatch.setattr(db, 'DB_FILE', str(database))
    db.init_db()
    db.init_db()
    with sqlite3.connect(database) as conn:
        columns = {row[1] for row in conn.execute('PRAGMA table_info(results)')}
        old = conn.execute("SELECT region, mode FROM results WHERE submission_id='old-attempt'").fetchone()
    assert {'region', 'mode', 'user_id', 'verification_status'} <= columns
    assert old == (None, None)
