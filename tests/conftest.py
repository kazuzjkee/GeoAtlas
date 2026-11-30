import os
import sys
import base64
import tempfile
import pytest
from fastapi.testclient import TestClient

os.environ["GEOATLAS_DATA_DIR"] = tempfile.mkdtemp(prefix="geoatlas_test_data_")
os.environ["DUEL_DATA_DIR"] = tempfile.mkdtemp(prefix="geoatlas_test_duel_")
os.environ["ENVIRONMENT"] = "development"
os.environ["MAIL_PROVIDER"] = "mock"
os.environ.setdefault("CSRF_TRUSTED_ORIGINS", "https://geoatlas.sfedu.ru")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server
import auth_service
from server import app, _rate_limit_store

server.DUEL_ROOMS_FILE = os.path.join(os.environ["DUEL_DATA_DIR"], "duel_rooms.json")


@pytest.fixture
def anon_client():
    _rate_limit_store.clear()
    auth_service.MOCK_MAILBOX.clear()
    tc = TestClient(app)
    tc.headers.update({"Sec-Fetch-Site": "same-origin"})
    return tc


@pytest.fixture
def client():
    _rate_limit_store.clear()
    auth_service.MOCK_MAILBOX.clear()
    cred = base64.b64encode(b"admin:admin").decode()
    tc = TestClient(app)
    tc.headers.update({"Authorization": f"Basic {cred}", "Sec-Fetch-Site": "same-origin"})
    return tc


@pytest.fixture
def student_client():
    import secrets
    import db

    email = f"student-{secrets.token_hex(8)}@example.test"
    user, _ = db.upsert_pending_registration_user(email, "Test Student", "TEST-GROUP", auth_service.hash_password("Test12345!"))
    db.mark_user_email_verified(email)
    token = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(token, "session"), int(user["id"]))
    tc = TestClient(app)
    tc.cookies.set(server.SESSION_COOKIE_NAME, token)
    tc.headers.update({"Sec-Fetch-Site": "same-origin"})
    return tc


@pytest.fixture
def auth_headers():
    cred = base64.b64encode(b"admin:admin").decode()
    return {"Authorization": f"Basic {cred}"}
