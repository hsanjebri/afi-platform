"""The widget routes through the real app: public for the access guard (the key and origin gate sits inside the
module), memory store and limiter, no key-management route."""
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.access import api_routes
from app.api import app
from modules.dalila_widget import contract, service

NOW = datetime(2026, 1, 1, tzinfo=UTC)
ORIGIN = "https://one.example"
BODY = {"question": "Quelles zones ?", "context": {"language": "fr"}}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("DALILA_WIDGET_STORE", "memory")
    monkeypatch.setenv("DALILA_WIDGET_LIMITER", "memory")
    service._reset_for_tests()
    monkeypatch.setattr(service.audit, "record", lambda event: event)
    yield TestClient(app)
    service._reset_for_tests()


def _issue():
    return contract.issue_site_key(site="One", allowed_origins=[ORIGIN], issued_by="admin", now=NOW)


def _post(client, key, origin=ORIGIN, path="/dalila/widget/ask"):
    headers = {"origin": origin}
    if key:
        headers["x-dalila-key"] = key
    return client.post(path, json=BODY, headers=headers)


@pytest.mark.parametrize("path", ["/dalila/widget/ask", "/carte/chatbot"])
def test_anonymous_request_with_valid_key_and_origin_answers(client, path):
    issued = _issue()
    r = _post(client, issued.key, path=path)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_revoked_key_401(client):
    issued = _issue()
    contract.revoke_site_key(key_id=issued.record.key_id, revoked_by="admin", now=NOW)
    r = _post(client, issued.key)
    assert r.status_code == 401 and r.json()["error"] == "revoked_key"


def test_wrong_origin_403(client):
    issued = _issue()
    r = _post(client, issued.key, origin="https://other.example")
    assert r.status_code == 403 and r.json()["error"] == "origin_not_allowed"


@pytest.mark.parametrize("path", ["/dalila/widget/ask", "/carte/chatbot"])
def test_preflight_204_for_a_registered_origin(client, path):
    _issue()
    r = client.options(path, headers={"origin": ORIGIN, "access-control-request-method": "POST"})
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == ORIGIN


def test_health_route_answers(client):
    r = client.get("/health/dalila_widget")
    assert r.status_code == 200
    assert r.json()["module"] == "dalila_widget"


def test_no_key_management_route():
    found = {(m, p) for m, p in api_routes(app.routes) if p.startswith(("/dalila/widget", "/carte"))}
    assert found == {("POST", "/dalila/widget/ask"), ("OPTIONS", "/dalila/widget/ask"),
                     ("POST", "/dalila/widget/spoken"), ("OPTIONS", "/dalila/widget/spoken"),
                     ("POST", "/carte/chatbot"), ("OPTIONS", "/carte/chatbot")}
