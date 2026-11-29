"""The learning log routes (#39): role matrix, limit bounds, undo by the signed-in person, audit actor from the session."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.api import app
from modules.audit import contract as audit
from modules.dalila_learning import contract as learning
from modules.dalila_learning import outbox
from modules.dalila_learning import store as store_module
from modules.dalila_learning.settings import get_dalila_learning_settings
from modules.dalila_learning.store import NewRecord
from modules.identity.testing import signed_in_client

AT = datetime(2026, 11, 29, 3, 15, tzinfo=timezone.utc)
CONCEPT = learning.ConceptRef(kind="zone", code=3)
ALLOWED = ["dalila_admin", "afi_agent"]
REFUSED = ["procurement_officer", "legal_admin", "super_admin", "director_general"]


class Trail:
    def __init__(self):
        self.entries = {}

    def __call__(self, event):
        audit.check_event(event)
        self.entries.setdefault(event.dedupe_key, event)
        return event


@pytest.fixture(autouse=True)
def memory_world(monkeypatch):
    monkeypatch.setenv("DALILA_LEARNING_STORE", "memory")
    get_dalila_learning_settings.cache_clear()
    store_module.reset()
    trail = Trail()
    monkeypatch.setattr(audit, "record", trail)
    real = outbox.flush
    monkeypatch.setattr(outbox, "flush", lambda store, record=None: real(store, trail))
    yield trail
    store_module.reset()
    get_dalila_learning_settings.cache_clear()


def publish(term="tounes") -> int:
    store = store_module.store()
    claim = store.claim(date(2026, 11, 29), AT, timedelta(minutes=60))
    store.stage(claim, [NewRecord(term, CONCEPT, 5, 2, "5/5")], [], [], "1/1")
    store.settle(claim, True, 10, [])
    store.release(claim)
    return store.published()[term].id


def client_for(monkeypatch, role):
    return signed_in_client(app, monkeypatch, [role])


@pytest.mark.parametrize("role", ALLOWED)
def test_allowed_roles_read_the_log(monkeypatch, role):
    sid = publish()
    client, _ = client_for(monkeypatch, role)
    response = client.get("/dalila/learning/synonyms")
    assert response.status_code == 200
    body = response.json()
    assert [(s["id"], s["term"], s["status"]) for s in body] == [(sid, "tounes", "published")]


@pytest.mark.parametrize("role", REFUSED)
def test_other_roles_are_refused(monkeypatch, role):
    sid = publish()
    client, _ = client_for(monkeypatch, role)
    assert client.get("/dalila/learning/synonyms").status_code == 403
    assert client.post(f"/dalila/learning/synonyms/{sid}/undo").status_code == 403
    assert learning.published_synonyms() == {"tounes": CONCEPT}   # nothing was undone


def test_anonymous_is_401(monkeypatch):
    from fastapi.testclient import TestClient
    sid = publish()
    anonymous = TestClient(app, base_url="https://testserver")
    assert anonymous.get("/dalila/learning/synonyms").status_code == 401
    assert anonymous.post(f"/dalila/learning/synonyms/{sid}/undo").status_code == 401


@pytest.mark.parametrize(("limit", "status"), [(0, 422), (1, 200), (200, 200), (201, 422)])
def test_limit_boundaries(monkeypatch, limit, status):
    client, _ = client_for(monkeypatch, "afi_agent")
    assert client.get("/dalila/learning/synonyms", params={"limit": limit}).status_code == status


def test_status_filter(monkeypatch):
    publish("tounes")
    client, _ = client_for(monkeypatch, "afi_agent")
    assert len(client.get("/dalila/learning/synonyms", params={"status": "published"}).json()) == 1
    assert client.get("/dalila/learning/synonyms", params={"status": "withdrawn"}).json() == []
    assert client.get("/dalila/learning/synonyms", params={"status": "bogus"}).status_code == 422


def test_undo_withdraws_and_the_actor_is_the_signed_in_user(monkeypatch, memory_world):
    sid = publish()
    client, user = client_for(monkeypatch, "afi_agent")
    response = client.post(f"/dalila/learning/synonyms/{sid}/undo", json={"by": "someone-else"})
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["withdrawn_by"]) == ("withdrawn", user.id)
    assert learning.published_synonyms() == {}
    event = memory_world.entries[f"dalila_learning:withdrawn:{sid}"]
    assert (event.actor, event.actor_kind) == (user.id, "user")


def test_undo_unknown_is_404_and_a_second_undo_is_idempotent(monkeypatch):
    sid = publish()
    client, _ = client_for(monkeypatch, "dalila_admin")
    assert client.post("/dalila/learning/synonyms/999/undo").status_code == 404
    assert client.post(f"/dalila/learning/synonyms/{sid}/undo").status_code == 200
    again = client.post(f"/dalila/learning/synonyms/{sid}/undo")
    assert (again.status_code, again.json()["status"]) == (200, "withdrawn")


def test_undo_of_a_staged_synonym_is_409(monkeypatch):
    store = store_module.store()
    claim = store.claim(date(2026, 11, 29), AT, timedelta(minutes=60))
    store.stage(claim, [NewRecord("staged-term", CONCEPT, 5, 2, "5/5")], [], [], "1/1")
    sid = store.live()["staged-term"].id
    client, _ = client_for(monkeypatch, "dalila_admin")
    assert client.post(f"/dalila/learning/synonyms/{sid}/undo").status_code == 409
    assert store.get(sid).status == "staged"
