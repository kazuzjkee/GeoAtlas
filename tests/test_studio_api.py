"""Map Studio contracts use real region identifiers and the existing project boundary."""

from io import StringIO
import csv


def test_anchor_avoids_holes_and_minor_multipolygon_parts():
    from shapely.geometry import MultiPolygon, Point, Polygon, mapping
    from routers.studio import _interior_anchor

    main = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)],
                   holes=[[(4, 4), (6, 4), (6, 6), (4, 6)]])
    island = Polygon([(20, 0), (21, 0), (21, 1), (20, 1)])
    anchor = _interior_anchor(mapping(MultiPolygon([island, main])))
    assert anchor is not None
    assert main.contains(Point(anchor["coordinates"]))
    assert anchor["clearance_deg"] > 0


def test_studio_page_and_auxiliary_sources(anon_client):
    page = anon_client.get("/studio")
    assert page.status_code == 200 and "public/studio.js" in page.text
    for region, count in (("rostov", 55), ("krasnodar", 44)):
        terrain = anon_client.get(f"/api/studio/terrain?region={region}")
        assert terrain.status_code == 200
        assert len(terrain.json()["municipalities"]) == count
        overlays = anon_client.get(f"/api/studio/overlays?region={region}")
        assert overlays.status_code == 200
        assert overlays.json()["hydro_urls"]["rivers"].startswith(f"/public/maps/{region}_rivers_")
        anchors = anon_client.get(f"/api/studio/anchors?region={region}")
        assert anchors.status_code == 200
        assert len(anchors.json()["points"]) == count
        from shapely.geometry import Point, shape
        geometry = anon_client.get(f"/api/analytics/geometry?region={region}").json()["features"]
        by_code = {item["oktmo"]: item for item in geometry if item["oktmo"] and not item["geometry_error"]}
        assert all(shape(by_code[code]["geojson"]).covers(Point(anchor["coordinates"]))
                   and anchor["clearance_deg"] > 0
                   for code, anchor in anchors.json()["points"].items())
    assert anon_client.get("/api/studio/terrain?region=russia").status_code == 400


def test_import_classification_and_export(anon_client):
    upload = anon_client.post("/api/studio/import", data={"region": "rostov", "column": "Значение"},
                              files={"file": ("values.csv", "\ufeffОКТМО;Значение\n60601000;1,5\n60602000;\n".encode(), "text/csv")})
    assert upload.status_code == 200, upload.text
    assert upload.json()["values"]["60601000"] == 1.5
    assert upload.json()["values"]["60602000"] is None
    bad = anon_client.post("/api/studio/import", data={"region": "rostov", "column": "Значение"},
                           files={"file": ("bad.csv", "ОКТМО;Значение\n60601000;=1+2\n".encode(), "text/csv")})
    assert bad.status_code == 200 and bad.json()["issues"]
    classification = anon_client.post("/api/studio/classify", json={"values": [1, 2, 3, 100, None],
                                                                       "method": "jenks", "bins": 2})
    assert classification.status_code == 200 and len(classification.json()["limits"]) == 3
    payload = {"region": "rostov", "title": "=SUM(1,2)", "indicator": "custom", "unit": "чел.",
               "year": "2024", "source": "=EVIL()", "values": {"60601000": 1.5, "60602000": None}}
    exported = anon_client.post("/api/studio/export.csv", json=payload)
    assert exported.status_code == 200 and exported.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(StringIO(exported.content.decode("utf-8-sig")), delimiter=";"))
    assert rows[1][3].startswith("'=SUM") and rows[1][7].startswith("'=EVIL")
    geojson = anon_client.post("/api/studio/export.geojson", json=payload)
    assert geojson.status_code == 200
    features = geojson.json()["features"]
    assert len(features) == 55
    by_code = {feature["properties"]["oktmo"]: feature for feature in features}
    assert by_code["60601000"]["properties"]["value"] == 1.5
    assert by_code["60602000"]["properties"]["value"] is None
    assert anon_client.post("/api/studio/export.csv", json={**payload, "region": "russia"}).status_code == 400
    assert anon_client.post("/api/studio/export.geojson", json={**payload, "values": {"99999999": 1}}).status_code == 400


def test_studio_project_ownership_and_validation(student_client):
    payload = {"title": "Map Studio · учебная карта", "description": "", "region": "rostov",
               "state": {"studio": {"version": 1, "region": "rostov", "source": "custom", "indicator": "custom",
                                    "custom": {"60601000": 2},
                                    "colors": ["#123456"]}}}
    created = student_client.post("/api/laboratory/projects", json=payload)
    assert created.status_code == 200, created.text
    project_id = created.json()["project"]["id"]
    assert student_client.get(f"/api/laboratory/projects/{project_id}").json()["project"]["state"]["studio"]["custom"]["60601000"] == 2
    invalid = student_client.put(f"/api/laboratory/projects/{project_id}", json={**payload,
        "state": {"studio": {"version": 1, "region": "rostov", "source": "custom", "indicator": "custom",
                             "custom": {"99999999": 2}}}})
    assert invalid.status_code == 400
    # A second account cannot read or mutate this project.
    from fastapi.testclient import TestClient
    import auth_service, db, secrets, server
    email = f"studio-other-{secrets.token_hex(6)}@example.test"
    user, _ = db.upsert_pending_registration_user(email, "Other", "TEST", auth_service.hash_password("Test12345!"))
    db.mark_user_email_verified(email)
    token = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token, "session"), int(user["id"]))
    other = TestClient(server.app)
    other.cookies.set(server.SESSION_COOKIE_NAME, token)
    other.headers.update({"Sec-Fetch-Site": "same-origin"})
    assert other.get(f"/api/laboratory/projects/{project_id}").status_code == 404
    assert other.delete(f"/api/laboratory/projects/{project_id}").status_code == 404
    assert student_client.delete(f"/api/laboratory/projects/{project_id}").status_code == 200
