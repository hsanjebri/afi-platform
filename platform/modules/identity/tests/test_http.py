from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie

import pytest
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from modules.identity import contract, service
from modules.identity.adapters import http as identity_http
from modules.identity.contract import SESSION_COOKIE, User
from modules.identity.settings import IdentitySettings
from modules.identity.testing import add_account, sign_in, signed_in_client, use_memory_identity

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
GOOD_PASSWORD = "brand-new-password-1"  # fake test value


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    s = IdentitySettings(_env_file=None, session_ttl_hours=12, invite_ttl_hours=72,
                         invite_url="https://example.test/invitation")
    monkeypatch.setattr(service, "get_identity_settings", lambda: s)
    return s


@pytest.fixture
def repo(monkeypatch):
    return use_memory_identity(monkeypatch)


def build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(identity_http.router)
    app.add_exception_handler(RequestValidationError, identity_http.redacted_validation_error)
    return app


@pytest.fixture
def client(repo):
    return TestClient(build_app(), base_url="https://testserver")


@pytest.fixture
def admin(repo, client):
    user, password = add_account(repo, ["super_admin"])
    sign_in(client, user.email, password)
    return user


def invite(client, roles=("finance",), email="new@example.test"):
    response = client.post("/admin/invitations", json={"email": email, "roles": list(roles)})
    assert response.status_code == 201, response.text
    return response.json()


def test_login_sets_a_safe_cookie(repo, client):
    user, password = add_account(repo, ["finance"])
    response = client.post("/auth/login", json={"email": user.email, "password": password})
    assert response.status_code == 200
    assert response.json() == {"id": user.id, "display_name": "Test User", "email": user.email, "roles": ["finance"]}
    cookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    morsel = cookie[SESSION_COOKIE]
    assert morsel["httponly"] is True
    assert morsel["samesite"].lower() == "lax"
    assert morsel["secure"] is True
    assert morsel["path"] == "/"
    assert morsel["max-age"] == str(12 * 3600)
    assert morsel.value and morsel.value not in response.text


def test_login_cookie_not_secure_when_configured(repo, client, monkeypatch):
    s = IdentitySettings(_env_file=None, cookie_secure=False)
    monkeypatch.setattr(service, "get_identity_settings", lambda: s)
    user, password = add_account(repo, ["finance"])
    response = client.post("/auth/login", json={"email": user.email, "password": password})
    assert "secure" not in response.headers["set-cookie"].lower()


def test_login_refusal_is_generic(repo, client):
    user, password = add_account(repo, ["finance"])
    inactive, inactive_password = add_account(repo, ["finance"], active=False)
    bodies = []
    for email, pw in [("nobody@example.test", password), (user.email, "wrong-password-123"),
                      (inactive.email, inactive_password)]:
        response = client.post("/auth/login", json={"email": email, "password": pw})
        assert response.status_code == 401
        assert "set-cookie" not in response.headers
        bodies.append(response.json())
    assert bodies[0] == bodies[1] == bodies[2] == {"detail": "Identifiants invalides."}


def test_me_requires_session(repo, client):
    assert client.get("/auth/me").status_code == 401
    client.cookies.set(SESSION_COOKIE, "forged-token")
    assert client.get("/auth/me").status_code == 401
    user, password = add_account(repo, ["finance"])
    client.cookies.clear()
    sign_in(client, user.email, password)
    response = client.get("/auth/me")
    assert response.status_code == 200
    assert response.json()["id"] == user.id


def test_logout_clears_cookie_and_session(repo, client):
    user, password = add_account(repo, ["finance"])
    sign_in(client, user.email, password)
    old = client.cookies.get(SESSION_COOKIE)
    response = client.post("/auth/logout")
    assert response.status_code == 204
    assert SESSION_COOKIE in response.headers["set-cookie"]
    assert "max-age=0" in response.headers["set-cookie"].lower()
    client.cookies.set(SESSION_COOKIE, old)
    assert client.get("/auth/me").status_code == 401
    assert client.post("/auth/logout").status_code == 204  # no session: still fine


def test_invitation_flow(repo, client, admin):
    issued = invite(client, roles=("finance", "technical"))
    assert issued["link"].endswith("#" + issued["token"])
    assert issued["link"].startswith("https://example.test/invitation#")
    anonymous = TestClient(build_app(), base_url="https://testserver")
    response = anonymous.post("/auth/invitations/accept", json={
        "token": issued["token"], "display_name": "New Person", "password": GOOD_PASSWORD})
    assert response.status_code == 201
    assert response.json()["display_name"] == "New Person"
    sign_in(anonymous, "new@example.test", GOOD_PASSWORD)
    me = anonymous.get("/auth/me").json()
    assert me["roles"] == ["finance", "technical"]
    assert me["email"] == "new@example.test"


def test_invitation_single_use_over_http(client, admin):
    issued = invite(client)
    body = {"token": issued["token"], "display_name": "New Person", "password": GOOD_PASSWORD}
    anonymous = TestClient(build_app(), base_url="https://testserver")
    assert anonymous.post("/auth/invitations/accept", json=body).status_code == 201
    second = anonymous.post("/auth/invitations/accept", json=body)
    assert second.status_code == 400
    assert second.json() == {"detail": "Invitation invalide ou expirée."}


def test_business_role_cannot_invite(repo, client):
    user, password = add_account(repo, ["procurement_officer"])
    sign_in(client, user.email, password)
    response = client.post("/admin/invitations", json={"email": "x@example.test", "roles": ["finance"]})
    assert response.status_code == 403
    anonymous = TestClient(build_app(), base_url="https://testserver")
    assert anonymous.post("/admin/invitations", json={"email": "x@example.test", "roles": ["finance"]}).status_code == 401


def test_invite_super_admin_role_rejected(client, admin):
    response = client.post("/admin/invitations", json={"email": "x@example.test", "roles": ["super_admin"]})
    assert response.status_code == 422


def test_invite_existing_account_conflicts(repo, client, admin):
    other, _ = add_account(repo, ["finance"])
    response = client.post("/admin/invitations", json={"email": other.email, "roles": ["finance"]})
    assert response.status_code == 409


def test_accept_after_email_taken_meanwhile_is_409(repo, client, admin):
    issued = invite(client)
    add_account(repo, ["technical"], email="new@example.test")
    users_before = set(repo._users)
    anonymous = TestClient(build_app(), base_url="https://testserver")
    response = anonymous.post("/auth/invitations/accept", json={
        "token": issued["token"], "display_name": "New Person", "password": GOOD_PASSWORD})
    assert response.status_code == 409
    assert set(repo._users) == users_before


def test_accept_weak_password_rejected(client, admin):
    issued = invite(client)
    anonymous = TestClient(build_app(), base_url="https://testserver")
    weak = anonymous.post("/auth/invitations/accept", json={
        "token": issued["token"], "display_name": "New Person", "password": "short"})
    assert weak.status_code == 422
    ok = anonymous.post("/auth/invitations/accept", json={
        "token": issued["token"], "display_name": "New Person", "password": GOOD_PASSWORD})
    assert ok.status_code == 201


@pytest.mark.parametrize("path,body", [
    ("/auth/login", {"email": "a@example.test", "password": "x", "extra": 1}),
    ("/auth/invitations/accept", {"token": "t", "display_name": "n", "password": "p", "extra": 1}),
    ("/admin/invitations", {"email": "a@example.test", "roles": ["finance"], "extra": 1}),
])
def test_unknown_fields_rejected(client, admin, path, body):
    response = client.post(path, json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"


SECRET_PASSWORD = "secret-fake-pass-987"  # fake test value
SECRET_TOKEN = "secret-fake-token-654"  # fake test value


@pytest.mark.parametrize("path,kwargs,expected", [
    ("/auth/login", {"json": {"password": SECRET_PASSWORD}}, 422),
    ("/auth/login", {"json": {"email": 12345, "password": SECRET_PASSWORD}}, 422),
    ("/auth/login", {"content": '{"email": "a@example.test", "password": "%s"}' % SECRET_PASSWORD,
                     "headers": {"content-type": "text/plain"}}, 422),
    ("/auth/invitations/accept", {"json": {"token": SECRET_TOKEN, "password": SECRET_PASSWORD}}, 422),
    ("/auth/invitations/accept", {"json": {"token": SECRET_TOKEN, "display_name": "N", "password": SECRET_PASSWORD,
                                           "extra": SECRET_PASSWORD}}, 422),
    ("/auth/invitations/accept", {"json": {"token": SECRET_TOKEN, "display_name": "N", "password": "weak"}}, 422),
    ("/auth/invitations/accept", {"json": {"token": SECRET_TOKEN, "display_name": "N", "password": SECRET_PASSWORD}}, 400),
])
def test_errors_do_not_echo_secrets(client, path, kwargs, expected):
    response = client.post(path, **kwargs)
    assert response.status_code == expected
    assert SECRET_PASSWORD not in response.text
    assert SECRET_TOKEN not in response.text
    detail = response.json()["detail"]
    if isinstance(detail, list):
        for item in detail:
            assert set(item) == {"loc", "type", "msg"}


def test_signed_in_client_helper(monkeypatch):
    app = build_app()
    client, user = signed_in_client(app, monkeypatch, ["finance"])
    response = client.get("/auth/me")
    assert response.status_code == 200
    assert response.json()["id"] == user.id


def test_current_user_dependency(repo, monkeypatch):
    app = build_app()
    calls = []
    real = contract.authenticate

    def counting(token, *, now=None):
        calls.append(token)
        return real(token, now=now)

    monkeypatch.setattr(contract, "authenticate", counting)

    @app.get("/throwaway")
    def throwaway(user: User = Depends(contract.current_user)):
        return {"id": user.id}

    @app.get("/throwaway-twice")
    def twice(first: User | None = Depends(identity_http.session_user), user: User = Depends(contract.current_user)):
        return {"id": user.id, "same": first is user}

    client = TestClient(app, base_url="https://testserver")
    assert client.get("/throwaway").status_code == 401
    user, password = add_account(repo, ["finance"])
    sign_in(client, user.email, password)
    assert client.get("/throwaway").json() == {"id": user.id}
    calls.clear()
    assert client.get("/throwaway-twice").json() == {"id": user.id, "same": True}
    assert len(calls) == 1
