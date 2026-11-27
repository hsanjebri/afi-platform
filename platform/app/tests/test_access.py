import logging
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.access import ANY_SESSION, POLICY, PUBLIC, _inner_routes, api_routes, enforce_access
from app.api import MODULES, app
from modules.identity import contract
from modules.identity.contract import ROLES, SESSION_COOKIE, SeedRefused
from modules.identity.settings import get_identity_settings
from modules.identity.testing import DEFAULT_PASSWORD, add_account, sign_in, signed_in_client, use_memory_identity

BUSINESS_ROUTES = [
    ("GET", "/tenders"), ("GET", "/alerts"), ("GET", "/tenders/{n}/alerts"), ("GET", "/alerts/stored"),
    ("GET", "/alerts/{alert_id}/history"), ("POST", "/lots/{lot_id}/events"), ("GET", "/lots/{lot_id}/events"),
    ("POST", "/alerts/{alert_id}/acknowledge"), ("GET", "/tenders/{n}/risk"), ("POST", "/or/schedule"),
    ("POST", "/or/what-if"), ("GET", "/or/backtest"), ("GET", "/tenders/{n}/save"), ("GET", "/or/save"),
    ("GET", "/rules/penalty"),
]
IDENTITY_ROUTES = [
    ("POST", "/auth/login"), ("POST", "/auth/logout"), ("GET", "/auth/me"), ("POST", "/auth/invitations/accept"),
    ("POST", "/admin/invitations"),
]
AUDIT_ROUTES = [("GET", "/audit/events"), ("GET", "/audit/events/{event_id}")]
SAMPLE_PARAMS = {"n": "1", "lot_id": "1.1", "alert_id": "abc", "event_id": "abc"}
GUARDED = sorted(key for key, rule in POLICY.items() if rule != PUBLIC)
NON_PUBLIC_NON_ADMIN = [key for key in GUARDED if key[1] not in ("/auth/me", "/auth/logout")]


def call(client, method, template):
    path = template.format(**SAMPLE_PARAMS)
    return client.request(method, path, json={}) if method == "POST" else client.request(method, path)


def test_policy_covers_every_route_exactly():
    found = api_routes(app.routes)
    assert set(found) == set(POLICY) and len(found) == len(set(found))
    assert set(BUSINESS_ROUTES + IDENTITY_ROUTES + AUDIT_ROUTES) <= set(found)
    assert {k for k in POLICY if k[1].startswith("/health/")} == {("GET", f"/health/{m}") for m in MODULES}
    assert _leaves(app.routes) <= {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}


def _leaves(routes) -> set[str]:
    """Paths of the entries that are neither an APIRoute nor a holder of routes."""
    out: set[str] = set()
    for entry in routes:
        if inner := _inner_routes(entry):
            out |= _leaves(inner)
        elif not isinstance(entry, APIRoute):
            out.add(entry.path)
    return out


def test_unlisted_route_is_refused(monkeypatch):
    other = FastAPI(dependencies=[Depends(enforce_access)])

    @other.get("/not-in-policy")
    def not_in_policy() -> dict:
        return {"secret": 1}

    assert TestClient(other).get("/not-in-policy").status_code == 401
    for roles in (["procurement_officer"], ["super_admin"]):
        client, _ = signed_in_client(other, monkeypatch, roles)
        assert client.get("/not-in-policy").status_code == 403


@pytest.mark.parametrize(("method", "template"), GUARDED)
def test_business_routes_refuse_without_session(monkeypatch, method, template):
    repo = use_memory_identity(monkeypatch)
    user, password = add_account(repo, ["procurement_officer"])
    live = contract.login(user.email, password)
    contract.logout(live.token)
    expired = contract.login(user.email, password, now=datetime.now(UTC) - timedelta(hours=100))
    for token in (None, "forged-token", live.token, expired.token):
        client = TestClient(app, base_url="https://testserver")
        if token:
            client.cookies.set(SESSION_COOKIE, token)
        assert call(client, method, template).status_code == 401, token


@pytest.mark.parametrize(("method", "template"), BUSINESS_ROUTES + AUDIT_ROUTES)
def test_super_admin_sees_no_business_data(monkeypatch, method, template):
    client, _ = signed_in_client(app, monkeypatch, ["super_admin"])
    assert call(client, method, template).status_code == 403


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize(("method", "template"), NON_PUBLIC_NON_ADMIN)
def test_matrix_refuses_and_allows(monkeypatch, method, template, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    status = call(client, method, template).status_code
    rule = POLICY[(method, template)]
    if rule == ANY_SESSION or role in rule:
        assert status not in (401, 403)
    else:
        assert status == 403


def test_validation_errors_are_redacted_on_the_app():
    client = TestClient(app)
    r = client.post("/auth/login", json={"password": "very-secret-pass-123"})
    assert r.status_code == 422 and "very-secret-pass-123" not in r.text and "input" not in r.text
    r = client.post("/auth/login", content="password=very-secret-pass-123", headers={"content-type": "text/plain"})
    assert r.status_code == 422 and "very-secret-pass-123" not in r.text and "input" not in r.text


def test_public_routes_answer_anonymously():
    client = TestClient(app)
    for path in ("/health", "/health/identity", "/docs"):
        assert client.get(path).status_code == 200
    assert client.get("/", follow_redirects=False).status_code == 307


def test_startup_seeds_super_admin(monkeypatch):
    repo = use_memory_identity(monkeypatch)
    monkeypatch.setenv("IDENTITY_SUPERADMIN_EMAIL", "root@example.test")
    monkeypatch.setenv("IDENTITY_SUPERADMIN_PASSWORD", DEFAULT_PASSWORD)
    get_identity_settings.cache_clear()
    for _ in range(2):
        with TestClient(app, base_url="https://testserver") as client:
            sign_in(client, "root@example.test", DEFAULT_PASSWORD)
            assert client.get("/auth/me").json()["roles"] == ["super_admin"]
    assert sum("super_admin" in rec.user.roles for rec in repo._users.values()) == 1


def test_startup_without_configuration_starts(monkeypatch, caplog):
    def boom(*a, **k):
        raise AssertionError("repository touched")

    monkeypatch.setattr("modules.identity.service.repository", boom)
    with caplog.at_level(logging.WARNING):
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
    assert "non configuré" in caplog.text


def test_startup_refuses_half_configuration(monkeypatch):
    use_memory_identity(monkeypatch)
    monkeypatch.setenv("IDENTITY_SUPERADMIN_EMAIL", "root@example.test")
    get_identity_settings.cache_clear()
    with pytest.raises(SeedRefused) as exc:
        with TestClient(app):
            pass
    assert DEFAULT_PASSWORD not in str(exc.value)
