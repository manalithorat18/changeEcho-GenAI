import base64
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from dashboard.server import app
from dashboard.project_api import project_intake


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CHANGEECHO_AUTH_DB_PATH", str(tmp_path / "accounts.sqlite3"))
    monkeypatch.delenv("CHANGEECHO_ALLOWED_SIGNUP_EMAILS", raising=False)
    monkeypatch.delenv("CHANGEECHO_SIGNUP_INVITE_CODE", raising=False)
    with TestClient(app) as test_client:
        yield test_client


def _create_account(client, email="dev@example.com", password="changeecho-pass", invite_code=""):
    return client.post(
        "/api/auth/signup",
        json={"email": email, "password": password, "invite_code": invite_code},
    )


def _zip_base64(files):
    archive_bytes = io.BytesIO()
    with zipfile.ZipFile(archive_bytes, "w") as archive:
        for name, contents in files.items():
            archive.writestr(name, contents)
    return base64.b64encode(archive_bytes.getvalue()).decode("ascii")


def test_protected_pages_and_apis_require_a_session(client):
    workspace_redirect = client.get("/", follow_redirects=False)
    report_redirect = client.get("/report?session_id=missing", follow_redirects=False)

    assert workspace_redirect.status_code == 303
    assert workspace_redirect.headers["location"] == "/login?next=%2F"
    assert report_redirect.status_code == 303
    assert report_redirect.headers["location"] == "/login?next=%2Freport%3Fsession_id%3Dmissing"
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/auth/me").status_code == 401


def test_signup_creates_local_account_and_http_only_session(client):
    response = _create_account(client, "  Dev@Example.com  ")

    assert response.status_code == 200
    assert response.json()["user"]["email"] == "dev@example.com"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert client.get("/").status_code == 200
    assert client.get("/api/auth/me").json()["user"]["email"] == "dev@example.com"


def test_signup_validates_password_and_rejects_duplicate_email(client):
    assert _create_account(client, password="short").status_code == 422
    assert _create_account(client).status_code == 200
    duplicate = _create_account(client, "DEV@example.com")

    assert duplicate.status_code == 409
    assert "Sign in instead" in duplicate.json()["detail"]


def test_signup_restrictions_require_allowlisted_email_and_invite_code(client, monkeypatch):
    monkeypatch.setenv("CHANGEECHO_ALLOWED_SIGNUP_EMAILS", "owner@example.com")
    monkeypatch.setenv("CHANGEECHO_SIGNUP_INVITE_CODE", "private-preview-code")

    wrong_email = _create_account(client, "other@example.com", invite_code="private-preview-code")
    wrong_code = _create_account(client, "owner@example.com", invite_code="incorrect")
    accepted = _create_account(client, "OWNER@example.com", invite_code="private-preview-code")

    assert wrong_email.status_code == 403
    assert wrong_code.status_code == 403
    assert accepted.status_code == 200
    assert accepted.json()["user"]["email"] == "owner@example.com"


def test_signup_allowlist_fails_closed_without_invite_code(client, monkeypatch):
    monkeypatch.setenv("CHANGEECHO_ALLOWED_SIGNUP_EMAILS", "owner@example.com")

    rejected = _create_account(client, "owner@example.com")

    assert rejected.status_code == 403


def test_login_rejects_wrong_password_and_creates_session_for_valid_password(client):
    _create_account(client)
    client.post("/api/auth/logout")

    wrong_password = client.post(
        "/api/auth/login",
        json={"email": "dev@example.com", "password": "incorrect-password"},
    )
    assert wrong_password.status_code == 401
    assert wrong_password.json()["detail"] == "Email or password is incorrect."

    signed_in = client.post(
        "/api/auth/login",
        json={"email": "DEV@example.com", "password": "changeecho-pass"},
    )
    assert signed_in.status_code == 200
    assert client.get("/api/auth/me").json()["user"]["email"] == "dev@example.com"


def test_logout_revokes_server_session(client):
    _create_account(client)

    response = client.post("/api/auth/logout")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert client.get("/api/auth/me").status_code == 401


def test_state_changing_requests_reject_a_different_origin(client):
    response = client.post(
        "/api/auth/signup",
        json={"email": "dev@example.com", "password": "changeecho-pass"},
        headers={"Origin": "https://attacker.example"},
    )

    assert response.status_code == 403


def test_project_analysis_session_is_private_to_its_owner(client):
    owner_client = client
    created = _create_account(owner_client)
    assert created.status_code == 200
    context = project_intake.from_zips(
        _zip_base64({"app.py": "def changed():\n    return True\n"}),
        diff_text="diff --git a/app.py b/app.py\n",
    )
    context.owner_user_id = created.json()["user"]["user_id"]
    context.latest_report = {"project": "private"}

    other_client = TestClient(app)
    other_account = _create_account(other_client, "other@example.com")
    assert other_account.status_code == 200
    try:
        assert owner_client.get(f"/api/project/report/{context.session_id}").json() == {"project": "private"}
        response = other_client.get(f"/api/project/report/{context.session_id}")
        assert response.status_code == 404
        assert response.json()["detail"] == "Analysis session not found."
    finally:
        other_client.close()
        project_intake.contexts.pop(context.session_id).temp_dir.cleanup()
