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
    server._rate_limit_store.clear()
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
    anon = TestClient(server.app, base_url="https://testserver", headers={"Sec-Fetch-Site": "same-origin"})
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


def test_registration_enabled_decoupled_from_legal_readiness_and_no_fake_requisites(legal_db, monkeypatch):
    import base64
    import auth_service

    anon = TestClient(server.app, base_url="https://testserver", headers={"Sec-Fetch-Site": "same-origin"})
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("GEOATLAS_REGISTRATION_ENABLED", "true")
    monkeypatch.setenv("GEOATLAS_LEGAL_STATUS", "draft")
    monkeypatch.delenv("GEOATLAS_OPERATOR_NAME", raising=False)
    monkeypatch.delenv("GEOATLAS_OPERATOR_CONTACT_EMAIL", raising=False)
    monkeypatch.delenv("GEOATLAS_OPERATOR_ADDRESS", raising=False)

    # 1. Technical availability works with draft documents, while legal readiness stays draft/false without fake requisites.
    cfg = anon.get("/api/auth/config").json()
    assert cfg["registration_enabled"] is True
    assert cfg["registration_allowed"] is True
    assert cfg["registration_mode"] == "enabled_draft"
    assert cfg["legal_status"] == "draft"
    assert cfg["legal_ready"] is False
    assert cfg["public_launch_ready"] is False
    assert len(cfg["public_launch_blockers"]) >= 2

    docs_bundle = anon.get("/api/legal/documents").json()
    assert docs_bundle["public_launch_ready"] is False
    assert all("ЧЕРНОВИК" in d["status_label"] for d in docs_bundle["documents"])
    privacy_text = " ".join(s["body"] for s in next(d for d in docs_bundle["documents"] if d["doc_key"] == "privacy")["sections"])
    assert "Не подтверждён" in privacy_text

    # 2. Functional map sections still enforce mandatory authentication (no guest access).
    assert anon.get("/map/rostov", follow_redirects=False).status_code in (302, 303, 307)
    assert anon.get("/api/auth/me").status_code == 401
    assert anon.get("/api/laboratory/projects").status_code == 401

    # Admin health reports independent server-side public launch readiness check.
    import db
    import secrets
    with db._conn() as conn:
        now = time.time()
        cur = conn.execute(
            "INSERT INTO users(email, full_name, role, email_verified, created_at, updated_at) VALUES (?,?,?,1,?,?)",
            ("admin_probe_312@geoatlas.local", "Admin Probe", "admin", now, now),
        )
        adm_id = int(cur.lastrowid)
        conn.commit()
    adm_tok = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(adm_tok, "session"), adm_id)
    adm_tc = TestClient(server.app, headers={"Sec-Fetch-Site": "same-origin"})
    adm_tc.cookies.set(server.SESSION_COOKIE_NAME, adm_tok)
    adm_health = adm_tc.get("/api/admin/system-health")
    assert adm_health.status_code == 200
    assert adm_health.json()["legal_readiness"]["public_launch_ready"] is False

    # 3. Synthetic registration works end-to-end (validation, separate consent, email verify, login, privacy cabinet).
    docs = {d["doc_key"]: d for d in docs_bundle["documents"]}
    payload = {
        "full_name": "Синтетический Студент",
        "email": "syn_reg_312@sfedu.test",
        "password": "StrongPassword123",
        "password_confirm": "StrongPassword123",
        "accept_terms": True,
        "accept_pd_consent": True,
        "terms_version": docs["terms"]["version"],
        "terms_sha256": docs["terms"]["sha256"],
        "consent_version": docs["consent"]["version"],
        "consent_sha256": docs["consent"]["sha256"],
    }
    auth_service.MOCK_MAILBOX.clear()
    res_reg = anon.post("/api/auth/register", json=payload)
    assert res_reg.status_code == 200, res_reg.text
    code = auth_service.MOCK_MAILBOX[-1]["code"]
    assert anon.post("/api/auth/verify-code", json={"email": payload["email"], "code": code}).status_code == 200
    login = anon.post("/api/auth/login", json={"email": payload["email"], "password": payload["password"]})
    assert login.status_code == 200
    assert anon.get("/map/rostov").status_code == 200
    assert len(anon.get("/api/privacy/me").json()["consents"]) >= 2

    # 4. GEOATLAS_LEGAL_STATUS=approved without operator requisites stays draft (no auto-approval).
    monkeypatch.setenv("GEOATLAS_LEGAL_STATUS", "approved")
    cfg_missing_req = anon.get("/api/auth/config").json()
    assert cfg_missing_req["legal_status"] == "draft"
    assert cfg_missing_req["legal_ready"] is False
    assert cfg_missing_req["public_launch_ready"] is False

    # 5. Approved status + operator requisites => public_launch_ready=True, mode='approved'.
    server._rate_limit_store.clear()
    monkeypatch.setenv("GEOATLAS_OPERATOR_NAME", "Тестовый оператор ЮФУ")
    monkeypatch.setenv("GEOATLAS_OPERATOR_CONTACT_EMAIL", "pd-test@sfedu.test")
    cfg_ok = anon.get("/api/auth/config").json()
    assert cfg_ok["registration_allowed"] is True
    assert cfg_ok["registration_mode"] == "approved"
    assert cfg_ok["legal_status"] == "approved"
    assert cfg_ok["legal_ready"] is True
    assert cfg_ok["public_launch_ready"] is True
    assert cfg_ok["public_launch_blockers"] == []

    # 6. Disabling GEOATLAS_REGISTRATION_ENABLED blocks registration even when legally approved.
    monkeypatch.setenv("GEOATLAS_REGISTRATION_ENABLED", "false")
    cfg_off = anon.get("/api/auth/config").json()
    assert cfg_off["registration_enabled"] is False
    assert cfg_off["registration_allowed"] is False
    assert cfg_off["registration_mode"] == "disabled"
    assert anon.post("/api/auth/register", json={**payload, "email": "disabled_312@sfedu.test"}).status_code == 503


def test_exact_document_version_sha256_verification_and_proof_proportionality(legal_db):
    anon = TestClient(server.app, base_url="https://testserver", headers={"Sec-Fetch-Site": "same-origin"})
    docs = {d["doc_key"]: d for d in anon.get("/api/legal/documents").json()["documents"]}

    # Stale version or mismatched sha256 rejected with 409 Conflict cleanly before user creation
    bad_hash = anon.post(
        "/api/auth/register",
        json={
            "full_name": "Hash Mismatch",
            "email": "mismatch@gmail.com",
            "password": "StrongPassword123",
            "password_confirm": "StrongPassword123",
            "accept_terms": True,
            "accept_pd_consent": True,
            "terms_version": docs["terms"]["version"],
            "terms_sha256": "0" * 64,
            "consent_version": docs["consent"]["version"],
            "consent_sha256": docs["consent"]["sha256"],
        },
    )
    assert bad_hash.status_code == 409
    assert db.get_user_by_email("mismatch@gmail.com") is None

    # Exact hashes + noisy long User-Agent succeed and record proportionate minimized proof
    long_ua = "Mozilla/5.0 " + ("X" * 250)
    ok = anon.post(
        "/api/auth/register",
        headers={"Sec-Fetch-Site": "same-origin", "User-Agent": long_ua},
        json={
            "full_name": "Exact Match User",
            "email": "exact_match@gmail.com",
            "password": "StrongPassword123",
            "password_confirm": "StrongPassword123",
            "accept_terms": True,
            "accept_pd_consent": True,
            "terms_version": docs["terms"]["version"],
            "terms_sha256": docs["terms"]["sha256"],
            "consent_version": docs["consent"]["version"],
            "consent_sha256": docs["consent"]["sha256"],
        },
    )
    assert ok.status_code == 200
    uid = int(db.get_user_by_email("exact_match@gmail.com")["id"])
    consents = legal_store.list_user_consents(uid)
    assert len(consents) == 2
    for c in consents:
        assert len(c["evidence"]["user_agent"]) <= 100
        assert c["evidence"]["proof_retention_days"] == legal_store.CONSENT_PROOF_RETENTION_DAYS
        assert c["evidence"]["proof_expires_at"] > c["granted_at"]

    c_auth = _client_with_session(uid)
    assert c_auth.post(
        "/api/privacy/consents",
        json={"doc_key": "consent", "purpose": "personal_data_processing", "doc_version": "0.9-stale"},
    ).status_code == 409


def test_consent_revocation_enforces_processing_stop_optional_email_and_deadlines(legal_db):
    c11 = _client_with_session(11)
    docs = {d["doc_key"]: d for d in c11.get("/api/legal/documents").json()["documents"]}

    # Grant PD consent + enable optional email notifications
    g = c11.post(
        "/api/privacy/consents",
        json={
            "doc_key": "consent",
            "purpose": "personal_data_processing",
            "doc_version": docs["consent"]["version"],
            "doc_sha256": docs["consent"]["sha256"],
        },
    )
    assert g.status_code == 200
    pd_cid = g.json()["consent"]["id"]

    assert c11.patch("/api/privacy/preferences", json={"optional_email_notifications": True}).status_code == 200
    assert legal_store.can_send_optional_email(11) is True

    # Creating a laboratory project works while consent is active
    lab_ok = c11.post("/api/laboratory/projects", json={"title": "До отзыва", "region": "rostov", "state": {}})
    assert lab_ok.status_code == 200

    # Revoking PD consent disables optional emails, restricts new PD processing writes, and creates a 30-day ticket
    rev = c11.post(f"/api/privacy/consents/{pd_cid}/revoke", json={"reason": "Отзываю согласие"})
    assert rev.status_code == 200
    assert rev.json()["consent"]["pd_processing_restricted"] is True
    assert legal_store.can_send_optional_email(11) is False
    assert c11.get("/api/privacy/me").json()["preferences"]["optional_email_notifications"] is False

    # Cannot re-enable optional notifications or create/modify lab project while PD consent is revoked
    assert c11.patch("/api/privacy/preferences", json={"optional_email_notifications": True}).status_code == 403
    assert c11.post("/api/laboratory/projects", json={"title": "После отзыва", "region": "rostov", "state": {}}).status_code == 403

    # Privacy cabinet, export (with strict no-store/Pragma headers) and deadlines still work
    exp = c11.get("/api/privacy/export")
    assert exp.status_code == 200
    cc = exp.headers.get("cache-control", "").lower()
    assert "no-store" in cc and "no-cache" in cc and "private" in cc
    assert exp.headers.get("pragma", "").lower() == "no-cache"
    assert exp.headers.get("expires") == "0"

    r_rect = c11.post("/api/privacy/requests", json={"request_type": "rectify", "note": "Уточнить ФИО"}).json()["request"]
    assert r_rect["due_at"] > r_rect["created_at"]
    assert "7" in r_rect["deadline_basis"]
    assert r_rect["is_overdue"] is False

    # Backdating created_at triggers is_overdue in both user overview & admin list
    with db._conn() as conn:
        conn.execute("UPDATE privacy_requests SET created_at=? WHERE id=?", (time.time() - 40 * 86400, r_rect["id"]))
        conn.commit()
    me_reqs = {r["id"]: r for r in c11.get("/api/privacy/me").json()["requests"]}
    assert me_reqs[r_rect["id"]]["is_overdue"] is True

    server.app.dependency_overrides[server.check_strict_admin] = lambda: {"id": 13, "role": "admin", "full_name": "Админ"}
    adm = TestClient(server.app, headers={"Sec-Fetch-Site": "same-origin"})
    adm_reqs = {r["id"]: r for r in adm.get("/api/admin/privacy-requests").json()["requests"]}
    assert adm_reqs[r_rect["id"]]["is_overdue"] is True

    # Re-granting consent lifts the restriction and restores lab writes
    assert c11.post(
        "/api/privacy/consents",
        json={
            "doc_key": "consent",
            "purpose": "personal_data_processing",
            "doc_version": docs["consent"]["version"],
            "doc_sha256": docs["consent"]["sha256"],
        },
    ).status_code == 200
    assert c11.post("/api/laboratory/projects", json={"title": "После возобновления", "region": "rostov", "state": {}}).status_code == 200


def test_registration_availability_and_legal_basis_separated(legal_db, monkeypatch):
    anon = TestClient(server.app, base_url="https://testserver", headers={"Sec-Fetch-Site": "same-origin"})
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("GEOATLAS_LEGAL_STATUS", "approved")
    monkeypatch.setenv("GEOATLAS_OPERATOR_NAME", "Тестовый оператор ЮФУ")
    monkeypatch.setenv("GEOATLAS_OPERATOR_CONTACT_EMAIL", "pd-test@sfedu.test")

    # Technical toggle disables registration even when legal docs are approved
    monkeypatch.setenv("GEOATLAS_REGISTRATION_ENABLED", "false")
    cfg_disabled = anon.get("/api/auth/config").json()
    assert cfg_disabled["legal_ready"] is True
    assert cfg_disabled["registration_enabled"] is False
    assert cfg_disabled["registration_allowed"] is False
    assert cfg_disabled["registration_mode"] == "disabled"
    assert anon.post(
        "/api/auth/register",
        json={
            "full_name": "Disabled Toggle",
            "email": "disabled_toggle@gmail.com",
            "password": "StrongPassword123",
            "password_confirm": "StrongPassword123",
            "accept_terms": True,
            "accept_pd_consent": True,
        },
    ).status_code == 503

    # Re-enable registration under non-consent legal basis (e.g. contract) -> accept_pd_consent is optional
    server._rate_limit_store.clear()
    monkeypatch.setenv("GEOATLAS_REGISTRATION_ENABLED", "true")
    monkeypatch.setenv("GEOATLAS_PD_LEGAL_BASIS", "contract")
    cfg_contract = anon.get("/api/auth/config").json()
    assert cfg_contract["registration_allowed"] is True
    assert cfg_contract["pd_legal_basis"] == "contract"
    assert cfg_contract["require_pd_consent"] is False
    res_contract = anon.post(
        "/api/auth/register",
        json={
            "full_name": "Contract User",
            "email": "contract_user@gmail.com",
            "password": "StrongPassword123",
            "password_confirm": "StrongPassword123",
            "accept_terms": True,
            "accept_pd_consent": False,
        },
    )
    assert res_contract.status_code == 200
    uid = int(db.get_user_by_email("contract_user@gmail.com")["id"])
    consents = legal_store.list_user_consents(uid)
    assert {(c["doc_key"], c["purpose"]) for c in consents} == {("terms", "terms_of_use")}
