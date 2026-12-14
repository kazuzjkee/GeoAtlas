"""Targeted Stage 4 security audit tests (isolated temp DBs only)."""
from __future__ import annotations

import base64
import io
import json
import secrets
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import auth_service
import db
import map_manager
import server
import statistics_table


def _make_student(group: str = "SEC-G1"):
    suffix = secrets.token_hex(6)
    email = f"sec-{suffix}@example.test"
    user, _ = db.upsert_pending_registration_user(
        email, f"Sec Student {suffix}", group, auth_service.hash_password("TestPass123!")
    )
    db.mark_user_email_verified(email)
    token = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token, "session"), int(user["id"]))
    client = TestClient(server.app, raise_server_exceptions=False)
    client.cookies.set(server.SESSION_COOKIE_NAME, token)
    client.headers.update({"Sec-Fetch-Site": "same-origin"})
    return client, db.get_user_by_email(email)


def _spoof_zip_sizes(raw_zip: bytes, spoof_size: int = 1) -> bytes:
    """Patch local and central directory file sizes to simulate spoofed ZIP headers."""
    data = bytearray(raw_zip)
    # Local file header signature PK\x03\x04 -> uncompressed size at offset +22..+26
    idx = 0
    while True:
        pos = data.find(b"PK\x03\x04", idx)
        if pos == -1:
            break
        data[pos + 22:pos + 26] = spoof_size.to_bytes(4, "little")
        idx = pos + 4
    # Central directory header signature PK\x01\x02 -> uncompressed size at offset +24..+28
    idx = 0
    while True:
        pos = data.find(b"PK\x01\x02", idx)
        if pos == -1:
            break
        data[pos + 24:pos + 28] = spoof_size.to_bytes(4, "little")
        idx = pos + 4
    return bytes(data)


def test_map_manager_streaming_zip_limit_rejects_spoofed_header(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "geoatlas.db"))
    monkeypatch.setattr(map_manager, "MAX_UNPACKED", 32 * 1024)
    db.init_db()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("layer.shp", b"A" * (128 * 1024))
        zf.writestr("layer.shx", b"B" * 128)
        zf.writestr("layer.dbf", b"C" * 128)

    # 1) Normal header exceeding MAX_UNPACKED
    with pytest.raises(map_manager.MapError, match="200 МБ"):
        map_manager._read_source(buf.getvalue(), "oversized.zip")

    # 2) Spoofed header sizes: rejected cleanly as MapError without extracting oversized stream
    spoofed = _spoof_zip_sizes(buf.getvalue(), spoof_size=16)
    with pytest.raises(map_manager.MapError):
        map_manager._read_source(spoofed, "bomb.zip")

    # 3) Direct streaming byte-counter enforcement even if ZIP stream yields > file_size
    orig_zipfile = zipfile.ZipFile

    class StreamBombZip(orig_zipfile):
        def infolist(self):
            items = super().infolist()
            for m in items:
                m.file_size = 16
            return items

        def open(self, name, mode="r", pwd=None, *, force_zip64=False):
            return io.BytesIO(b"A" * (64 * 1024))

    monkeypatch.setattr(map_manager.zipfile, "ZipFile", StreamBombZip)
    with pytest.raises(map_manager.MapError, match="200 МБ"):
        map_manager._read_source(buf.getvalue(), "stream_bomb.zip")


def test_map_manager_configure_rejects_html_and_publish_rolls_back_files(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "geoatlas.db"))
    db.init_db()

    geojson = json.dumps({
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"id": "1", "name": "One"},
             "geometry": {"type": "Polygon", "coordinates": [[[39, 47], [39.1, 47], [39.1, 47.1], [39, 47.1], [39, 47]]]}},
            {"type": "Feature", "properties": {"id": "2", "name": "Two"},
             "geometry": {"type": "Polygon", "coordinates": [[[39.2, 47], [39.3, 47], [39.3, 47.1], [39.2, 47.1], [39.2, 47]]]}},
        ],
    }).encode("utf-8")

    draft = map_manager.create_draft(geojson, "layer.geojson", "Safe Region")
    map_id = draft["id"]

    with pytest.raises(map_manager.MapError, match="обычный текст"):
        map_manager.configure(map_id, 1, {
            "title": "<script>alert(1)</script>",
            "name_field": "name",
            "id_field": "id",
            "source": "Test",
            "license": "CC BY 4.0",
        })

    map_manager.configure(map_id, 1, {
        "title": "Clean Region",
        "name_field": "name",
        "id_field": "id",
        "source": "Test",
        "license": "CC BY 4.0",
        "rights_confirmed": True,
        "legal_reviewed": True,
    })
    map_manager.verify(map_id, 1)

    orig_conn = db._conn

    class FailingCommitConn:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, item):
            return getattr(self._inner, item)

        def commit(self):
            raise RuntimeError("simulated DB commit failure")

    monkeypatch.setattr(db, "_conn", lambda: FailingCommitConn(orig_conn()))
    with pytest.raises(RuntimeError, match="simulated DB commit failure"):
        map_manager.publish(map_id, 1)
    monkeypatch.setattr(db, "_conn", orig_conn)

    # Ready staging file restored and unpublished target/manifest cleaned up
    assert (map_manager.root() / ".staging" / f"{map_id}-v1-ready.geojson").is_file()
    assert not (map_manager.root() / map_id / "v1" / "geometry.geojson").exists()
    assert not (map_manager.root() / map_id / "v1" / "manifest.json").exists()


def test_statistics_table_streaming_xlsx_limit_and_macros(monkeypatch):
    monkeypatch.setattr(statistics_table, "MAX_XLSX_UNPACKED", 16 * 1024)
    from geo_statistics import Options

    # XLSX worksheet exceeding streaming unpacked budget
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/_rels/workbook.xml.rels",
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        zf.writestr("xl/workbook.xml",
                    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<sheets><sheet name="S1" sheetId="1" r:id="rId1"/></sheets></workbook>')
        zf.writestr("xl/worksheets/sheet1.xml",
                    "<worksheet><sheetData>" + (" " * (32 * 1024)) + "</sheetData></worksheet>")

    with pytest.raises(ValueError, match="лимит распаковки XLSX"):
        statistics_table.parse(buf.getvalue(), "oversized.xlsx", Options())

    # Spoofed header sizes inside XLSX where stream yields > MAX_XLSX_UNPACKED must fail in _BoundedZipStream
    orig_zipfile = zipfile.ZipFile

    class SpoofedXlsxZip(orig_zipfile):
        def infolist(self):
            items = super().infolist()
            for m in items:
                m.file_size = 16
            return items

        def getinfo(self, name):
            info = super().getinfo(name)
            info.file_size = 16
            return info

        def open(self, name, mode="r", pwd=None, *, force_zip64=False):
            member_name = name.filename if isinstance(name, zipfile.ZipInfo) else name
            if member_name.endswith("sheet1.xml"):
                return io.BytesIO(b"<worksheet><sheetData>" + (b" " * (32 * 1024)) + b"</sheetData></worksheet>")
            return io.BytesIO(
                b'<Types/>' if member_name == "[Content_Types].xml" else
                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
                if member_name.endswith(".rels") else
                b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="S1" sheetId="1" r:id="rId1"/></sheets></workbook>'
            )

    monkeypatch.setattr(statistics_table.zipfile, "ZipFile", SpoofedXlsxZip)
    with pytest.raises(ValueError, match="лимит распаковки XLSX"):
        statistics_table.parse(buf.getvalue(), "spoofed_stream.xlsx", Options())
    monkeypatch.setattr(statistics_table.zipfile, "ZipFile", orig_zipfile)

    # ActiveX / externalLink entry rejected
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/activeX/activeX1.xml", "<ax/>")
    with pytest.raises(ValueError, match="Макросы и вложения"):
        statistics_table.parse(bad_buf.getvalue(), "activex.xlsx", Options())


def test_laboratory_projects_rejects_basic_auth_with_403():
    suffix = secrets.token_hex(5)
    username = f"basiclab_{suffix}"
    pw = "TeacherPass123!"
    db.save_teacher_db({
        "teacher_id": f"t-{suffix}",
        "username": username,
        "password_hash": auth_service.hash_password(pw),
        "role": "teacher",
        "full_name": "Basic Teacher",
    })
    cred = base64.b64encode(f"{username}:{pw}".encode()).decode()
    basic = TestClient(server.app, raise_server_exceptions=False)
    basic.headers.update({"Authorization": f"Basic {cred}", "Sec-Fetch-Site": "same-origin"})

    assert basic.get("/api/laboratory/projects").status_code == 403
    assert basic.get("/api/laboratory/projects/1").status_code == 403
    assert basic.post("/api/laboratory/projects", json={"title": "Test", "region": "rostov"}).status_code == 403
    assert basic.put("/api/laboratory/projects/1", json={"title": "Test", "region": "rostov"}).status_code == 403
    assert basic.delete("/api/laboratory/projects/1").status_code == 403


def test_education_invalid_invite_throttle_is_bounded(monkeypatch):
    import routers.education as edu_router

    monkeypatch.setattr(edu_router, "_INVITE_MAX_KEYS", 3)
    with edu_router._invalid_invites_lock:
        edu_router._invalid_invites.clear()

    stud, _ = _make_student()
    for _ in range(5):
        r = stud.post("/api/education/join", json={"token": "x" * 24})
        assert r.status_code == 404
    assert stud.post("/api/education/join", json={"token": "x" * 24}).status_code == 429

    # Verify LRU/cap eviction keeps dictionary bounded
    with edu_router._invalid_invites_lock:
        for i in range(10):
            edu_router._prune_invalid_invites(1e12)
            edu_router._invalid_invites[f"ip-{i}"] = edu_router.deque([1e12], maxlen=5)
        assert len(edu_router._invalid_invites) <= 3
        edu_router._invalid_invites.clear()


def test_admin_html_pins_chartjs_and_help_rbac_enforced():
    admin_html = (Path(__file__).resolve().parent.parent / "admin.html").read_text(encoding="utf-8")
    assert "https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js" in admin_html
    assert 'src="https://cdn.jsdelivr.net/npm/chart.js"' not in admin_html

    guest = TestClient(server.app, raise_server_exceptions=False)
    assert guest.get("/api/help/image/passport.jpg").status_code == 401
    stud, _ = _make_student()
    guides = stud.get("/api/help").json()["guides"]
    assert all(g["role"] == "all" for g in guides)
    assert stud.get("/api/help/image/..%2Fserver.py").status_code == 404


def test_send_code_blocks_unregistered_bypass_and_health_live(monkeypatch):
    monkeypatch.setenv("GEOATLAS_REGISTRATION_ENABLED", "true")
    monkeypatch.setattr(
        auth_service,
        "send_auth_email",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("SMTP must not be called")),
    )
    client = TestClient(server.app, raise_server_exceptions=False)
    live = client.get("/api/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"

    resp = client.post(
        "/api/auth/send-code",
        json={"email": "new-bypass@example.test", "full_name": "Attacker", "group_name": "G"},
        headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert resp.status_code == 200
    assert db.get_user_by_email("new-bypass@example.test") is None


def test_inline_json_escaping_and_ws_duel_origin_guard():
    payload = server._safe_inline_json({"name": "</script><script>alert(1)</script>"})
    assert "</script>" not in payload
    assert "<" not in payload and ">" not in payload

    from starlette.websockets import WebSocketDisconnect

    client, _ = _make_student()
    room = client.post("/api/duel/create", json={"mode": "center", "region": "rostov"}).json()
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"/ws/duel/{room['room_id']}/{room['player_id']}",
            headers={"Origin": "https://evil.example"},
        ):
            pass
    assert exc_info.value.code == 1000  # No WS route is registered
    assert not any(getattr(r, "path", "").startswith("/ws/duel") for r in server.app.routes)
    assert client.post(f"/api/duel/action/{room['room_id']}", headers={"Origin": "https://evil.example"},
                       json={"player_id": room["player_id"], "action": "cancel"}).status_code == 403
