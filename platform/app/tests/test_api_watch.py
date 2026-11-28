"""The regulatory watch over HTTP: readers list the items, only the legal administrator decides, and every decision
is audited. Pages are the invented fixtures; the only hosts are reserved `.invalid` names; no socket is opened."""
from pathlib import Path

import pytest

from app.api import app
from modules.audit import contract as audit
from modules.audit import service as audit_service
from modules.identity.contract import ROLES
from modules.identity.testing import signed_in_client
from modules.proc_watch import service
from modules.proc_watch.settings import get_watch_settings

FIXTURES = Path(__file__).parents[2] / "modules" / "proc_watch" / "tests" / "fixtures"
LISTING = "https://portail.invalid/avis"
READERS = {"legal_admin", "director_general", "procurement_officer"}


class FakeFetcher:
    def get(self, target: str) -> bytes:
        name = "page1" if target.endswith("page=1") else "vide"
        return (FIXTURES / f"fictif_portail_{name}.html").read_bytes()


@pytest.fixture(autouse=True)
def seeded(monkeypatch):
    for key, value in {"WATCH_ENABLED": "true", "WATCH_LISTING_URL": LISTING, "WATCH_STORE": "memory",
                       "WATCH_MAX_PAGES": "1"}.items():
        monkeypatch.setenv(key, value)
    get_watch_settings.cache_clear()
    service._reset_memory_store()
    audit_service._reset_memory_store()
    report = service.run_watch(fetcher=FakeFetcher())
    assert report.items_new == 3
    yield
    service._reset_memory_store()
    audit_service._reset_memory_store()
    get_watch_settings.cache_clear()


def as_roles(monkeypatch, *roles):
    return signed_in_client(app, monkeypatch, list(roles))


def items(client, **params):
    r = client.get("/watch/items", params=params)
    assert r.status_code == 200
    return r.json()


def test_readers_list_pending_items(monkeypatch):
    for role in sorted(READERS):
        client, _ = as_roles(monkeypatch, role)
        body = items(client, status="pending")
        assert len(body["items"]) == 3 and {i["status"] for i in body["items"]} == {"pending"}
    assert items(client, limit=1)["items"].__len__() == 1
    assert client.get("/watch/items", params={"limit": 0}).status_code == 422
    assert client.get("/watch/items", params={"limit": 201}).status_code == 422
    assert client.get("/watch/items", params={"status": "applied"}).status_code == 422


def test_listing_carries_latest_digest(monkeypatch):
    client, _ = as_roles(monkeypatch, "director_general")
    body = items(client)
    digest = body["digest"]
    assert digest["new_count"] == 3 == len(digest["entries"])
    stored = {i["id"]: i for i in body["items"]}
    for entry in digest["entries"]:
        item = stored[entry["item_id"]]
        for field in ("title", "reference", "published_on_text", "link"):
            assert entry[field] == item[field], field
    assert set(stored) == {e["item_id"] for e in digest["entries"]}


@pytest.mark.parametrize("role", sorted(set(ROLES) - {"legal_admin"}))
def test_only_legal_admin_can_decide(monkeypatch, role):
    client, _ = as_roles(monkeypatch, role)
    target = items(as_roles(monkeypatch, "legal_admin")[0])["items"][0]["id"]
    client, _ = as_roles(monkeypatch, role)
    r = client.post(f"/watch/items/{target}/decision", json={"decision": "accepted"})
    assert r.status_code == 403
    admin, _ = as_roles(monkeypatch, "legal_admin")
    assert {i["status"] for i in items(admin)["items"]} == {"pending"}
    assert audit.list_events(module="proc_watch") == []


def test_no_session_gets_401():
    from fastapi.testclient import TestClient
    client = TestClient(app, base_url="https://localhost")
    assert client.post("/watch/items/1/decision", json={"decision": "accepted"}).status_code == 401
    assert client.get("/watch/items").status_code == 401


def test_decision_is_audited_with_who_and_when(monkeypatch):
    client, user = as_roles(monkeypatch, "legal_admin")
    target = items(client)["items"][0]
    r = client.post(f"/watch/items/{target['id']}/decision", json={"decision": "rejected", "note": "hors périmètre"})
    assert r.status_code == 200
    body = r.json()
    assert (body["status"], body["decided_by_id"], body["decision_note"]) == ("rejected", user.id, "hors périmètre")
    assert body["decided_at"] is not None
    events = audit.list_events(f"watch_item:{target['id']}", module="proc_watch")
    assert len(events) == 1
    event = events[0]
    assert (event.actor, event.action, event.validation.by) == (user.id, "proc_watch.item_rejected", user.id)
    assert event.validation.at is not None and "hors périmètre" not in event.model_dump_json()
    assert items(client, status="pending")["items"].__len__() == 2


def test_multi_role_account_with_legal_admin_can_decide(monkeypatch):
    client, user = as_roles(monkeypatch, "legal_admin", "procurement_officer")
    target = items(client)["items"][0]["id"]
    r = client.post(f"/watch/items/{target}/decision", json={"decision": "accepted"})
    assert r.status_code == 200 and r.json()["decided_by_id"] == user.id


def test_same_decision_twice_is_200_and_repairs_the_audit(monkeypatch):
    client, _ = as_roles(monkeypatch, "legal_admin")
    target = items(client)["items"][0]["id"]
    real = audit.record

    def failing(event):
        raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OperationalError")

    monkeypatch.setattr(audit, "record", failing)
    r = client.post(f"/watch/items/{target}/decision", json={"decision": "accepted"})
    assert r.status_code == 503 and "journal indisponible" in r.json()["detail"]
    assert audit.list_events(module="proc_watch") == []
    monkeypatch.setattr(audit, "record", real)
    again = client.post(f"/watch/items/{target}/decision", json={"decision": "accepted"})
    assert again.status_code == 200 and again.json()["status"] == "accepted"
    assert len(audit.list_events(f"watch_item:{target}", module="proc_watch")) == 1
    assert client.post(f"/watch/items/{target}/decision", json={"decision": "accepted"}).status_code == 200
    assert len(audit.list_events(f"watch_item:{target}", module="proc_watch")) == 1


def test_conflicting_decision_is_409(monkeypatch):
    client, _ = as_roles(monkeypatch, "legal_admin")
    target = items(client)["items"][0]
    assert client.post(f"/watch/items/{target['id']}/decision", json={"decision": "accepted"}).status_code == 200
    r = client.post(f"/watch/items/{target['id']}/decision", json={"decision": "rejected"})
    assert r.status_code == 409 and r.json()["detail"] == "Cet élément est déjà décidé."
    assert target["title"] not in r.text
    assert [i["status"] for i in items(client)["items"] if i["id"] == target["id"]] == ["accepted"]


def test_unknown_item_is_404(monkeypatch):
    client, _ = as_roles(monkeypatch, "legal_admin")
    r = client.post("/watch/items/9999/decision", json={"decision": "accepted"})
    assert r.status_code == 404 and r.json()["detail"] == "Élément de veille introuvable."


@pytest.mark.parametrize("body", [
    {}, {"decision": "applied"}, {"decision": "accepted", "extra": 1}, {"decision": "accepted", "note": "x" * 2001},
    {"decision": "accepted", "note": 5},
])
def test_bad_body_is_422(monkeypatch, body):
    client, _ = as_roles(monkeypatch, "legal_admin")
    target = items(client)["items"][0]["id"]
    r = client.post(f"/watch/items/{target}/decision", json=body)
    assert r.status_code == 422
    assert "zorbles" not in r.text
    assert {i["status"] for i in items(client)["items"]} == {"pending"}


def test_validation_pins_roles():
    from app.access import POLICY, WATCH_READERS, WATCH_VALIDATORS
    from modules.proc_watch import contract
    assert WATCH_READERS == contract.READER_ROLES == frozenset(READERS)
    assert WATCH_VALIDATORS == contract.VALIDATOR_ROLES == frozenset({"legal_admin"})
    assert POLICY[("GET", "/watch/items")] == WATCH_READERS
    assert POLICY[("POST", "/watch/items/{item_id}/decision")] == WATCH_VALIDATORS
    from modules.proc_watch.adapters.http import MAX_NOTE_LENGTH
    assert MAX_NOTE_LENGTH == service.MAX_NOTE_LENGTH == 2000


def test_health_is_public_and_reports_disabled(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("WATCH_ENABLED", "false")
    get_watch_settings.cache_clear()
    r = TestClient(app).get("/health/proc_watch")
    assert r.status_code == 200 and r.json()["details"]["enabled"] is False
