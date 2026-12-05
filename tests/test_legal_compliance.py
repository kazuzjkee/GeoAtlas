"""Unit & API tests for GeoAtlas 3.0.0-rc2 Russian legal compliance & privacy controls."""
from __future__ import annotations

import secrets
import sqlite3
import time

from fastapi.testclient import TestClient
import pytest

import atlas_store
import auth_service
import db
import legal_store
import server


@pytest.fixture
def legal_db(tmp_path, monkeypatch):
    data_dir = tmp_path / "legal_data"
    data_dir.mkdir()
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))
    monkeypatch.setattr(auth_service, "_CACHED_PEPPER", None)
    auth_service.MOCK_MAILBOX.clear()
    db.init_db()
    with db._conn() as conn:
        now = time.time()
        conn.executemany(
            "INSERT INTO users(id, email, full_name, role, email_verified, created_at, updated_at) VALUES (?,?,?,?,1,?,?)",
            [
                (10, "legacy@sfedu.test", "Существующий Студент", "student", now - 86400, now - 86400),
                (11, "other@sfedu.test", "Другой Студент", "student", now, now),
                (12, "teacher@sfedu.test", "Преподаватель", "teacher", now, now),
                (13, "admin@sfedu.test", "Администратор", "admin", now, now),
            ],
        )
        conn.commit()
    yield data_dir
    server.app.dependency_overrides.clear()


def _client_with_session(uid: int) -> TestClient:
    tok = secrets.token_urlsafe(32)
    thash = auth_service.hash_token(tok, "session")
    db.create_user_session(thash, uid, auth_method="password")
    tc = TestClient(server.app)
    tc.cookies.set(server.SESSION_COOKIE_NAME, tok)
    tc.headers.update({"Sec-Fetch-Site": "same-origin"})
    return tc


def test_public_legal_pages_before_login_and_controlled_versioning(legal_db, monkeypatch):
    anon = TestClient(server.app)
    for route in ("/privacy", "/terms", "/consent", "/cookies", "/licenses", "/legal"):
        resp = anon.get(route)
        assert resp.status_code == 200, route

    api_res = anon.get("/api/legal/documents")
    assert api_res.status_code == 200
    body = api_res.json()
    assert body["status"] == "draft"
    assert len(body["documents"]) == 6
    for doc in body["documents"]:
        assert doc["status"] == "draft"
        assert len(doc["sha256"]) == 64

    # Switching to approved requires explicit operator metadata
    monkeypatch.setenv("GEOATLAS_LEGAL_STATUS", "approved")
    monkeypatch.setenv("GEOATLAS_OPERATOR_NAME", "Тестовый оператор ЮФУ")
    monkeypatch.setenv("GEOATLAS_OPERATOR_CONTACT_EMAIL", "pd-test@sfedu.example")
    approved_res = anon.get("/api/legal/documents").json()
    assert approved_res["status"] == "approved"


def test_separate_consent_required_on_register_and_no_fake_consents_for_existing_users(legal_db):
    anon = TestClient(server.app, headers={"Sec-Fetch-Site": "same-origin"})
    # Legacy user existed before migration v6 -> MUST NOT have fake consent rows
    assert legal_store.list_user_consents(10) == []
    overview = legal_store.get_privacy_overview(10)
    assert overview["requires_consent_review"] is True

    # Missing separate accept_pd_consent -> 400
    bad = anon.post(
        "/api/auth/register",
        json={
            "full_name": "Новый Студент",
            "email": "new_pd@gmail.com",
            "password": "StrongPassword123",
            "password_confirm": "StrongPassword123",
            "accept_terms": True,
            "accept_pd_consent": False,
        },
    )
    assert bad.status_code == 400

    # Both checkboxes accepted (without optional notifications) -> 200 + verifiable consent records
    ok = anon.post(
        "/api/auth/register",
        json={
            "full_name": "Новый Студент",
            "email": "new_pd@gmail.com",
            "password": "StrongPassword123",
            "password_confirm": "StrongPassword123",
            "accept_terms": True,
            "accept_pd_consent": True,
            "notify_optional": False,
        },
    )
    assert ok.status_code == 200
    u = db.get_user_by_email("new_pd@gmail.com")
    consents = legal_store.list_user_consents(int(u["id"]))
    keys = {(c["doc_key"], c["purpose"], c["status"]) for c in consents}
    assert ("terms", "terms_of_use", "granted") in keys
    assert ("consent", "personal_data_processing", "granted") in keys
    assert all(c["purpose"] != "optional_notifications" for c in consents)
    # Raw IP address is hashed, never persisted verbatim
    for c in consents:
        assert "127.0.0.1" not in str(c["evidence"])
        assert len(c["evidence"].get("ip_hash", "")) == 64


def test_privacy_cabinet_isolation_revocation_sessions_and_content_moderation(legal_db):
    # Migration v5->v6 idempotency check preserving pre-existing data
    with db._conn() as conn:
        conn.execute("DROP TABLE user_consents")
        conn.execute("DELETE FROM schema_migrations WHERE version >= 6")
        conn.commit()
    db.init_db()
    db.init_db()
    with db._conn() as conn:
        vers = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
        assert vers == [v for v, _, _ in db.SCHEMA_MIGRATIONS]

    c10 = _client_with_session(10)
    _second_tok = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(_second_tok, "session"), 10, auth_method="oidc")
    c11 = _client_with_session(11)

    # Grant consent explicitly for user 10, rectify profile, export personal data
    g = c10.post("/api/privacy/consents", json={"doc_key": "consent", "purpose": "personal_data_processing"})
    assert g.status_code == 200
    cid = g.json()["consent"]["id"]

    assert c10.patch("/api/privacy/profile", json={"full_name": "Исправленный Студент", "grp": "ГЕО-401"}).status_code == 200
    assert c10.patch("/api/privacy/preferences", json={"optional_email_notifications": True}).status_code == 200

    exp = c10.get("/api/privacy/export")
    assert exp.status_code == 200
    assert exp.json()["profile"]["full_name"] == "Исправленный Студент"
    assert "password_hash" not in str(exp.json())

    # User 11 CANNOT revoke User 10's consent or revoke User 10's session
    assert c11.post(f"/api/privacy/consents/{cid}/revoke", json={"reason": "hijack"}).status_code == 403
    s10 = c10.get("/api/privacy/sessions").json()["sessions"]
    assert len(s10) == 2
    other_sid = next(s["session_id"] for s in s10 if not s["is_current"])
    assert c11.delete(f"/api/privacy/sessions/{other_sid}").status_code == 404

    # User 10 revokes own other session & revokes own consent & opens deletion request
    assert c10.delete(f"/api/privacy/sessions/{other_sid}").status_code == 200
    assert len(c10.get("/api/privacy/sessions").json()["sessions"]) == 1
    assert c10.post(f"/api/privacy/consents/{cid}/revoke", json={"reason": "Не требуется"}).status_code == 200
    req = c10.post("/api/privacy/requests", json={"request_type": "delete_account", "note": "Прошу удалить аккаунт"})
    assert req.status_code == 200
    req_id = req.json()["request"]["id"]

    # Teacher creates & publishes atlas, User 10 reports it, strict admin restricts -> 451
    t_client = _client_with_session(12)
    created = t_client.post(
        "/api/atlases",
        json={
            "title": "Пользовательский атлас",
            "discipline": "География",
            "region": "rostov",
            "category": "custom",
            "chapters": [{"id": "ch1", "title": "Глава 1", "blocks": [{"id": "b1", "type": "text", "title": "Текст", "body": "Описание"}]}],
        },
    ).json()["atlas"]
    t_client.post(f"/api/atlases/{created['id']}/publish", json={"visibility": "published"})
    rep = c10.post(
        "/api/legal/reports",
        json={"target_type": "atlas", "target_id": created["id"], "reason": "Нарушение лицензии"},
    )
    assert rep.status_code == 200
    rep_id = rep.json()["report"]["id"]

    # Non-admin denied admin endpoints
    assert c10.get("/api/admin/content-reports").status_code == 403

    server.app.dependency_overrides[server.check_strict_admin] = lambda: {"id": 13, "role": "admin", "full_name": "Админ"}
    adm = TestClient(server.app, headers={"Sec-Fetch-Site": "same-origin"})
    assert len(adm.get("/api/admin/privacy-requests").json()["requests"]) >= 1
    assert adm.patch(
        f"/api/admin/privacy-requests/{req_id}",
        json={"status": "in_review", "resolution_note": "На проверке 273-ФЗ"},
    ).status_code == 200
    assert adm.patch(
        f"/api/admin/content-reports/{rep_id}",
        json={"action": "restrict", "admin_note": "Доступ ограничен"},
    ).status_code == 200

    # Student sees HTTP 451 on restricted atlas
    assert c10.get(f"/api/atlases/{created['id']}").status_code == 451
