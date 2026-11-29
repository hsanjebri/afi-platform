"""The site key routes of the admin console (#39): the secret leaves once, the list never carries it, roles are split."""
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.dalila_widget import contract, service
from modules.dalila_widget.store import MemoryKeyStore
from modules.identity.testing import signed_in_client

NOW = datetime(2026, 11, 29, tzinfo=UTC)
ISSUE = {"site": "AFI carte", "allowed_origins": ["https://afi.example"]}
SECRET_FIELDS = {"key", "secret", "secret_sha256", "hash", "sha256"}


@pytest.fixture(autouse=True)
def world(monkeypatch):
    store = MemoryKeyStore()
    monkeypatch.setattr(service, "store", lambda: store)
    audit_events = []
    monkeypatch.setattr(service.audit, "record", lambda event: audit_events.append(event) or event)
    return audit_events


def client_for(monkeypatch, role):
    return signed_in_client(app, monkeypatch, [role])


def keys_of(body):
    if isinstance(body, dict):
        for k, v in body.items():
            yield k
            yield from keys_of(v)
    elif isinstance(body, list):
        for item in body:
            yield from keys_of(item)


def test_issue_returns_the_secret_once_and_the_list_never_does(monkeypatch):
    admin, user = client_for(monkeypatch, "dalila_admin")
    issued = admin.post("/dalila/widget/keys", json=ISSUE)
    assert issued.status_code == 201
    assert issued.headers["cache-control"] == "no-store"
    full = issued.json()["key"]
    assert full.startswith("dlw_") and issued.json()["record"]["issued_by"] == user.id
    for role in ("dalila_admin", "afi_agent"):
        client, _ = client_for(monkeypatch, role)
        listing = client.get("/dalila/widget/keys")
        assert listing.status_code == 200
        body = listing.json()
        assert [k["key_id"] for k in body] == [issued.json()["record"]["key_id"]]
        assert not (set(keys_of(body)) & SECRET_FIELDS)
        assert full not in listing.text and full.split("_", 2)[2] not in listing.text


def test_issued_by_comes_from_the_session_not_the_body(monkeypatch):
    admin, user = client_for(monkeypatch, "dalila_admin")
    refused = admin.post("/dalila/widget/keys", json={**ISSUE, "issued_by": "someone-else"})
    assert refused.status_code == 422                                    # unknown body field
    assert admin.post("/dalila/widget/keys", json=ISSUE).json()["record"]["issued_by"] == user.id


def test_issue_refusals_carry_a_reason_code(monkeypatch):
    admin, _ = client_for(monkeypatch, "dalila_admin")
    bad = admin.post("/dalila/widget/keys", json={"site": "x", "allowed_origins": []})
    assert (bad.status_code, bad.json()["detail"]) == (422, {"reason": "no_origin"})
    assert admin.post("/dalila/widget/keys", json=ISSUE).status_code == 201
    taken = admin.post("/dalila/widget/keys", json=ISSUE)
    assert (taken.status_code, taken.json()["detail"]) == (409, {"reason": "origin_taken"})


def test_revoke_then_second_revoke_and_unknown(monkeypatch):
    admin, user = client_for(monkeypatch, "dalila_admin")
    key_id = admin.post("/dalila/widget/keys", json=ISSUE).json()["record"]["key_id"]
    revoked = admin.post(f"/dalila/widget/keys/{key_id}/revoke")
    assert (revoked.status_code, revoked.json()["revoked_by"]) == (200, user.id)
    assert not (set(keys_of(revoked.json())) & SECRET_FIELDS)
    assert admin.post(f"/dalila/widget/keys/{key_id}/revoke").status_code == 409
    assert admin.post("/dalila/widget/keys/000000000000/revoke").status_code == 404


def test_legacy_origin_only_toggle(monkeypatch):
    admin, _ = client_for(monkeypatch, "dalila_admin")
    key_id = admin.post("/dalila/widget/keys", json=ISSUE).json()["record"]["key_id"]
    on = admin.post(f"/dalila/widget/keys/{key_id}/legacy-origin-only", json={"enabled": True})
    assert (on.status_code, on.json()["legacy_origin_only"]) == (200, True)
    off = admin.post(f"/dalila/widget/keys/{key_id}/legacy-origin-only", json={"enabled": False})
    assert off.json()["legacy_origin_only"] is False
    assert admin.post(f"/dalila/widget/keys/{key_id}/legacy-origin-only", json={}).status_code == 422


def test_afi_agent_reads_but_cannot_issue_revoke_or_flag(monkeypatch):
    admin, _ = client_for(monkeypatch, "dalila_admin")
    key_id = admin.post("/dalila/widget/keys", json=ISSUE).json()["record"]["key_id"]
    agent, _ = client_for(monkeypatch, "afi_agent")
    assert agent.get("/dalila/widget/keys").status_code == 200
    assert agent.post("/dalila/widget/keys", json={**ISSUE, "site": "other",
                                                   "allowed_origins": ["https://x.example"]}).status_code == 403
    assert agent.post(f"/dalila/widget/keys/{key_id}/revoke").status_code == 403
    assert agent.post(f"/dalila/widget/keys/{key_id}/legacy-origin-only", json={"enabled": True}).status_code == 403
    assert len(contract.list_site_keys()) == 1 and contract.list_site_keys()[0].revoked_at is None


@pytest.mark.parametrize("role", ["procurement_officer", "legal_admin", "super_admin", "director_general"])
def test_other_roles_are_refused_everywhere(monkeypatch, role):
    client, _ = client_for(monkeypatch, role)
    assert client.get("/dalila/widget/keys").status_code == 403
    assert client.post("/dalila/widget/keys", json=ISSUE).status_code == 403
    assert client.post("/dalila/widget/keys/abc/revoke").status_code == 403
    assert contract.list_site_keys() == []


def test_anonymous_is_401():
    anonymous = TestClient(app, base_url="https://testserver")
    assert anonymous.get("/dalila/widget/keys").status_code == 401
    assert anonymous.post("/dalila/widget/keys", json=ISSUE).status_code == 401
    assert anonymous.post("/dalila/widget/keys/abc/revoke").status_code == 401
