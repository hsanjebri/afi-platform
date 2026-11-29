from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie

import pytest
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from modules.identity import contract, service
from modules.identity.adapters import http as identity_http
from modules.identity import totp
from modules.identity.contract import CHALLENGE_COOKIE, MAX_FAILED_SIGN_INS, SESSION_COOKIE, IssuedInvitation, User
from modules.identity.settings import IdentitySettings
from modules.identity.testing import (
    DEFAULT_PASSWORD,
    add_account,
    current_code,
    enrol_super_admin,
    sign_in,
    sign_in_super_admin,
    signed_in_client,
    use_memory_identity,
)

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)
GOOD_PASSWORD = "brand-new-password-1"  # fake test value


@pytest.fixture(autouse=True)
def settings(monkeypatch, repo):  # repo first: it sets the key the settings read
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
    secret = enrol_super_admin(repo, user)
    sign_in_super_admin(client, user.email, password, secret)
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
    ("/auth/login/code", {"code": "123456", "extra": 1}),
    ("/auth/enrolment", {"code": "123456", "extra": 1}),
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
    ("/auth/login/code", {"json": {"code": SECRET_PASSWORD, "extra": SECRET_TOKEN}}, 422),
    ("/auth/login/code", {"json": {"code": 123456}}, 422),
    ("/auth/login/code", {"json": {"code": SECRET_PASSWORD}}, 401),
    ("/auth/enrolment", {"json": {"code": SECRET_PASSWORD}}, 401),
])
def test_errors_do_not_echo_secrets(client, path, kwargs, expected):
    client.cookies.set(CHALLENGE_COOKIE, SECRET_TOKEN, path="/auth")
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


def start_login(client, user, password):
    response = client.post("/auth/login", json={"email": user.email, "password": password})
    assert response.status_code == 202, response.text
    return response


def failures(repo, user) -> int:
    return repo._users[user.id].failed_sign_ins


def test_login_challenge_for_super_admin(repo, client):
    user, password = add_account(repo, ["super_admin"])
    enrol_super_admin(repo, user)
    response = start_login(client, user, password)
    body = response.json()
    assert body["step"] == "code" and set(body) == {"step", "expires_at"}
    cookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    morsel = cookie[CHALLENGE_COOKIE]
    assert morsel["httponly"] is True
    assert morsel["samesite"].lower() == "lax"
    assert morsel["secure"] is True
    assert morsel["path"] == "/auth"
    assert morsel["max-age"] == str(5 * 60)
    assert morsel.value and morsel.value not in response.text
    assert SESSION_COOKIE not in response.headers["set-cookie"]
    assert client.get("/auth/me").status_code == 401


def test_login_step_is_enrol_when_not_enrolled(repo, client):
    user, password = add_account(repo, ["super_admin"])
    assert start_login(client, user, password).json()["step"] == "enrol"


def test_code_route_opens_session(repo, client):
    user, password = add_account(repo, ["super_admin"])
    secret = enrol_super_admin(repo, user)
    start_login(client, user, password)
    response = client.post("/auth/login/code", json={"code": current_code(secret)})
    assert response.status_code == 200
    assert response.json()["id"] == user.id
    headers = response.headers.get_list("set-cookie")
    session = next(h for h in headers if h.startswith(SESSION_COOKIE + "="))
    assert "httponly" in session.lower()
    challenge = next(h for h in headers if h.startswith(CHALLENGE_COOKIE + "="))
    assert "max-age=0" in challenge.lower() and "path=/auth" in challenge.lower()
    assert client.get("/auth/me").status_code == 200
    assert client.post("/auth/login/code", json={"code": current_code(secret)}).status_code == 401  # challenge gone


def test_enrolment_routes(repo, client):
    user, password = add_account(repo, ["super_admin"])
    start_login(client, user, password)
    shown = client.get("/auth/enrolment")
    assert shown.status_code == 200
    data = shown.json()
    assert set(data) == {"secret", "otpauth_uri", "account", "issuer"}
    assert data["account"] == user.email and data["issuer"] == "AFI"
    assert data["otpauth_uri"].startswith("otpauth://totp/") and data["secret"] in data["otpauth_uri"]
    secret = totp.from_base32(data["secret"])
    assert client.get("/auth/enrolment").json() == data  # reading does not consume
    confirmed = client.post("/auth/enrolment", json={"code": current_code(secret)})
    assert confirmed.status_code == 200 and confirmed.json()["id"] == user.id
    assert client.get("/auth/me").status_code == 200
    assert repo._users[user.id].totp_enrolled_at is not None
    assert client.get("/auth/enrolment").status_code == 401  # challenge consumed


def test_enrolment_without_challenge_is_401(client):
    assert client.get("/auth/enrolment").status_code == 401
    assert client.post("/auth/enrolment", json={"code": "123456"}).status_code == 401
    assert client.post("/auth/login/code", json={"code": "123456"}).status_code == 401


def test_enrolment_refused_for_code_challenge(repo, client):
    user, password = add_account(repo, ["super_admin"])
    enrol_super_admin(repo, user)
    start_login(client, user, password)
    assert client.get("/auth/enrolment").status_code == 401


def test_wrong_code_is_401_and_counted(repo, client):
    user, password = add_account(repo, ["super_admin"])
    secret = enrol_super_admin(repo, user)
    start_login(client, user, password)
    wrong = "000000" if current_code(secret) != "000000" else "111111"
    response = client.post("/auth/login/code", json={"code": wrong})
    assert response.status_code == 401
    assert response.json() == {"detail": "Code invalide ou connexion expirée."}
    assert SESSION_COOKIE not in response.headers.get("set-cookie", "")
    assert failures(repo, user) == 1


def test_code_length_boundary(repo, client):
    user, password = add_account(repo, ["super_admin"])
    enrol_super_admin(repo, user)
    start_login(client, user, password)
    assert client.post("/auth/login/code", json={"code": "x" * 256}).status_code == 401
    assert failures(repo, user) == 1
    assert client.post("/auth/login/code", json={"code": "x" * 257}).status_code == 422
    assert client.post("/auth/login/code", json={"code": 123456}).status_code == 422
    assert client.post("/auth/login/code", json={"code": ""}).status_code == 422
    assert failures(repo, user) == 1


def test_locked_login_is_indistinguishable(repo, client):
    user, password = add_account(repo, ["finance"])
    wrong = client.post("/auth/login", json={"email": user.email, "password": "wrong-password-123"})
    for _ in range(MAX_FAILED_SIGN_INS - 1):
        client.post("/auth/login", json={"email": user.email, "password": "wrong-password-123"})
    locked = client.post("/auth/login", json={"email": user.email, "password": password})
    assert locked.status_code == wrong.status_code == 401
    assert locked.json() == wrong.json() == {"detail": "Identifiants invalides."}
    assert "set-cookie" not in locked.headers


def test_locked_super_admin_gets_no_challenge(repo, client):
    user, password = add_account(repo, ["super_admin"])
    enrol_super_admin(repo, user)
    for _ in range(MAX_FAILED_SIGN_INS):
        client.post("/auth/login", json={"email": user.email, "password": "wrong-password-123"})
    locked = client.post("/auth/login", json={"email": user.email, "password": password})
    assert locked.status_code == 401 and "set-cookie" not in locked.headers


def test_missing_totp_key_is_503(repo, client, monkeypatch):
    user, password = add_account(repo, ["super_admin"])
    keyless = IdentitySettings(_env_file=None, totp_key="")
    monkeypatch.setattr(service, "get_identity_settings", lambda: keyless)
    response = client.post("/auth/login", json={"email": user.email, "password": password})
    assert response.status_code == 503
    assert response.json() == {"detail": "Codes d'authentification indisponibles : configuration à vérifier."}
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize(
    ("method", "path", "enrolled"),
    [("post", "/auth/login/code", True), ("get", "/auth/enrolment", False), ("post", "/auth/enrolment", False)],
)
def test_missing_totp_key_is_503_on_code_routes(repo, client, monkeypatch, method, path, enrolled):
    user, password = add_account(repo, ["super_admin"])
    secret = enrol_super_admin(repo, user) if enrolled else None
    start_login(client, user, password)
    good_code = current_code(secret) if secret else "123456"
    for bad_key in ("", "not-a-valid-key"):
        broken = IdentitySettings(_env_file=None, totp_key=bad_key)
        monkeypatch.setattr(service, "get_identity_settings", lambda broken=broken: broken)
        kwargs = {} if method == "get" else {"json": {"code": good_code}}
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 503, response.text
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {"detail": "Codes d'authentification indisponibles : configuration à vérifier."}
        assert SESSION_COOKIE not in response.headers.get("set-cookie", "")
        assert bad_key not in response.text or bad_key == ""
        if secret:
            assert totp.to_base32(secret) not in response.text


def test_enrolment_code_length_boundary(repo, client):
    user, password = add_account(repo, ["super_admin"])
    start_login(client, user, password)
    assert client.post("/auth/enrolment", json={"code": "x" * 256}).status_code == 401
    assert failures(repo, user) == 1
    assert client.post("/auth/enrolment", json={"code": "x" * 257}).status_code == 422
    assert client.post("/auth/enrolment", json={"code": 123456}).status_code == 422
    assert client.post("/auth/enrolment", json={"code": ""}).status_code == 422
    assert failures(repo, user) == 1


def test_sensitive_responses_are_not_cached(repo, client):
    user, password = add_account(repo, ["super_admin"])
    secret = enrol_super_admin(repo, user)
    other, other_password = add_account(repo, ["finance"])
    responses = [
        client.post("/auth/login", json={"email": user.email, "password": "wrong-password-123"}),
        client.post("/auth/login", json={"email": user.email, "password": password}),
        client.post("/auth/login/code", json={"code": "x"}),
        client.get("/auth/enrolment"),
        client.post("/auth/enrolment", json={"code": "x"}),
        client.post("/auth/login/code", json={"code": current_code(secret)}),
        client.post("/auth/login", json={"email": other.email, "password": other_password}),
    ]
    assert [r.status_code for r in responses] == [401, 202, 401, 401, 401, 200, 200]
    for r in responses:
        assert r.headers["cache-control"] == "no-store"


def test_sign_in_log_route(repo, client, admin):
    other, _ = add_account(repo, ["finance"])
    client.cookies.clear()
    sign_in(client, other.email, DEFAULT_PASSWORD)
    assert client.get("/admin/sign-ins").status_code == 403
    anonymous = TestClient(build_app(), base_url="https://testserver")
    assert anonymous.get("/admin/sign-ins").status_code == 401


def test_sign_in_log_lists_newest_first(repo, client, admin):
    rows = client.get("/admin/sign-ins").json()
    assert [r["outcome"] for r in rows] == ["signed_in", "code_requested"]
    assert rows[0]["email"] == admin.email and rows[0]["user_id"] == admin.id
    assert set(rows[0]) == {"id", "at", "user_id", "email", "outcome", "account_locked"}
    assert rows[0]["at"] >= rows[1]["at"]
    assert len(client.get("/admin/sign-ins", params={"limit": 1}).json()) == 1
    assert client.get("/admin/sign-ins", params={"user_id": "0" * 32}).json() == []
    for params in ({"limit": 0}, {"limit": 501}, {"user_id": "not-hex"}):
        response = client.get("/admin/sign-ins", params=params)
        assert response.status_code == 422
        for item in response.json()["detail"]:
            assert set(item) == {"loc", "type", "msg"}
    assert client.get("/admin/sign-ins", params={"limit": 500}).status_code == 200


def test_invitation_hides_link_when_sent(client, admin, monkeypatch):
    real_invite = service.invite
    for delivery, shown in (("sent", False), ("not_configured", True), ("failed", True)):
        def fake(email, roles, invited_by, *, now=None, delivery=delivery):
            made = real_invite(email, roles, invited_by, now=now)
            return IssuedInvitation(invitation=made.invitation, token=made.token, link=made.link, delivery=delivery)

        monkeypatch.setattr(contract, "invite", fake)
        response = client.post("/admin/invitations", json={"email": f"{delivery}@example.test", "roles": ["finance"]})
        assert response.status_code == 201
        body = response.json()
        assert body["delivery"] == delivery
        assert (body["token"] is not None) == shown and (body["link"] is not None) == shown
