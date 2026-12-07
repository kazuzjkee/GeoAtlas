"""API and data safety checks for GeoAtlas Unified Map Workspace search."""

from io import BytesIO
import secrets
import zipfile

import geopandas as gpd
from fastapi.testclient import TestClient
from shapely.geometry import Polygon


def _build_shapefile_zip(tmp_path):
    shp = tmp_path / "custom_districts.shp"
    gpd.GeoDataFrame(
        {"CODE": ["101", "102"], "NAME": ["Берёзовый участок", "Степной массив"]},
        geometry=[
            Polygon([(39.1, 47.1), (39.3, 47.1), (39.3, 47.3), (39.1, 47.3)]),
            Polygon([(39.3, 47.1), (39.5, 47.1), (39.5, 47.3), (39.3, 47.3)]),
        ],
        crs="EPSG:4326",
    ).to_file(shp, encoding="utf-8")
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for part in tmp_path.glob("custom_districts.*"):
            archive.write(part, part.name)
    return buf.getvalue()


def test_workspace_search_builtin_region_normalization_and_scoping(anon_client):
    res_rostov = anon_client.get("/api/map-workspace/search", params={"q": "азов", "region": "rostov"})
    assert res_rostov.status_code == 200
    body = res_rostov.json()
    assert body["region"] == "rostov"
    assert len(body["results"]) >= 1
    assert any("Азов" in item["name"] for item in body["results"])
    first = body["results"][0]
    assert first["region"] == "rostov"
    assert first["capabilities"]["passport"] is True
    assert first["capabilities"]["analytics"] is True
    assert first["capabilities"]["terrain3d"] is True

    # Scoped to Krasnodar: Rostov municipalities should be excluded, Krasnodar items found.
    res_krd = anon_client.get("/api/map-workspace/search", params={"q": "сочи", "region": "krasnodar"})
    assert res_krd.status_code == 200
    krd_items = res_krd.json()["results"]
    assert any("Сочи" in item["name"] for item in krd_items)
    assert all(item["region"] == "krasnodar" for item in krd_items)

    # е/ё equivalence works seamlessly on Cyrillic place names (e.g. Вешенская / Вёшенская).
    res_e = anon_client.get("/api/map-workspace/search", params={"q": "вешен", "region": "rostov"})
    assert res_e.status_code == 200
    assert any("Вёшен" in item["name"] or "Вешен" in item["name"] for item in res_e.json()["results"])


def test_workspace_search_imported_region_respects_visibility_and_no_fake_stats(client, tmp_path, monkeypatch):
    import auth_service
    import db
    import server

    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "geoatlas.db"))
    db.init_db()

    user, _ = db.upsert_pending_registration_user(
        "ws-student@example.test",
        "WS Student",
        "TEST",
        auth_service.hash_password("Test12345!"),
    )
    db.mark_user_email_verified("ws-student@example.test")
    token = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token, "session"), int(user["id"]))

    student_client = TestClient(server.app)
    student_client.cookies.set(server.SESSION_COOKIE_NAME, token)
    student_client.headers.update({"Sec-Fetch-Site": "same-origin"})

    upload = client.post(
        "/api/upload-map",
        files={"file": ("custom.zip", _build_shapefile_zip(tmp_path), "application/zip")},
        data={"region_name": "Учебный полигон"},
    )
    assert upload.status_code == 200, upload.text
    meta = upload.json()
    slug, map_id = meta["slug"], meta["id"]

    # Unpublished draft must not be exposed to anonymous/student search.
    assert student_client.get("/api/map-workspace/search", params={"q": "берез", "region": slug}).status_code == 404

    base = f"/api/admin/user-maps/{map_id}/versions/1"
    cfg = {
        "title": "Учебный полигон",
        "name_field": "NAME",
        "id_field": "CODE",
        "source": "Тестовый набор",
        "license": "Тест",
        "source_date": "2026-01-01",
        "rights_confirmed": True,
        "legal_reviewed": True,
    }
    assert client.patch(f"{base}/configure", json=cfg).status_code == 200
    assert client.post(f"{base}/verify").status_code == 200
    assert client.post(f"{base}/publish").status_code == 200

    # Matching via 'е' must find 'Берёзовый участок', with empty metrics and no fake analytical capabilities.
    search = student_client.get("/api/map-workspace/search", params={"q": "берез", "region": slug})
    assert search.status_code == 200
    items = search.json()["results"]
    assert len(items) == 1
    item = items[0]
    assert item["name"] == "Берёзовый участок"
    assert "population" not in item["metrics"]
    assert "area_km2" not in item["metrics"]
    assert item["capabilities"]["passport"] is False
    assert item["capabilities"]["analytics"] is False
    assert item["capabilities"]["terrain3d"] is False
