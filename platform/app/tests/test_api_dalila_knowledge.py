"""The knowledge edit routes (#39): role matrix, refusal reason codes, personal data refused and never stored."""
import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.audit import contract as audit
from modules.dalila_data import contract, knowledge_edit, knowledge_edit_store
from modules.dalila_data.settings import get_dalila_settings
from modules.dalila_data.tests.knowledge_helpers import FAKE_PHONE
from modules.identity.testing import signed_in_client

BODY = {"entry_id": "1", "question": "Quelle surface ?", "answer": "500 m2.", "keywords": ["surface"]}
ALLOWED = ["dalila_admin", "afi_agent"]
REFUSED = ["procurement_officer", "legal_admin", "super_admin", "director_general"]


@pytest.fixture(autouse=True)
def world(monkeypatch):
    monkeypatch.setenv("DALILA_KNOWLEDGE_EDIT_STORE", "memory")
    get_dalila_settings.cache_clear()
    knowledge_edit_store.reset()
    events = {}
    monkeypatch.setattr(audit, "record", lambda e: events.setdefault(e.dedupe_key, e))
    monkeypatch.setattr(knowledge_edit, "_entry_ids", lambda: {"1", "3"})
    yield events
    knowledge_edit_store.reset()
    get_dalila_settings.cache_clear()


def client_for(monkeypatch, role):
    return signed_in_client(app, monkeypatch, [role])


@pytest.mark.parametrize("role", ALLOWED)
def test_allowed_roles_edit_list_and_undo(monkeypatch, role):
    client, user = client_for(monkeypatch, role)
    created = client.post("/dalila/knowledge/edits", json=BODY)
    assert created.status_code == 201
    edit = created.json()
    assert (edit["by"], edit["entry_id"], edit["undone"]) == (user.id, "1", False)
    assert [e["edit_id"] for e in client.get("/dalila/knowledge/edits").json()] == [edit["edit_id"]]
    undone = client.post(f"/dalila/knowledge/edits/{edit['edit_id']}/undo")
    assert (undone.status_code, undone.json()["undone"], undone.json()["undone_by"]) == (200, True, user.id)


@pytest.mark.parametrize("role", REFUSED)
def test_other_roles_are_refused_and_nothing_is_stored(monkeypatch, role):
    client, _ = client_for(monkeypatch, role)
    assert client.get("/dalila/knowledge/edits").status_code == 403
    assert client.post("/dalila/knowledge/edits", json=BODY).status_code == 403
    assert client.post("/dalila/knowledge/edits/abc/undo").status_code == 403
    assert contract.list_knowledge_edits() == []


def test_anonymous_is_401():
    anonymous = TestClient(app, base_url="https://testserver")
    assert anonymous.get("/dalila/knowledge/edits").status_code == 401
    assert anonymous.post("/dalila/knowledge/edits", json=BODY).status_code == 401
    assert anonymous.post("/dalila/knowledge/edits/abc/undo").status_code == 401


def test_by_in_the_body_is_rejected(monkeypatch):
    client, _ = client_for(monkeypatch, "afi_agent")
    assert client.post("/dalila/knowledge/edits", json={**BODY, "by": "someone-else"}).status_code == 422
    assert contract.list_knowledge_edits() == []


def test_personal_data_is_422_with_the_reason_and_nothing_persisted(monkeypatch, world):
    client, _ = client_for(monkeypatch, "afi_agent")
    response = client.post("/dalila/knowledge/edits", json={**BODY, "answer": f"Appelez {FAKE_PHONE}"})
    assert (response.status_code, response.json()["detail"]) == (422, {"reason": "personal_data"})
    assert FAKE_PHONE not in response.text
    assert contract.list_knowledge_edits() == [] and world == {}


@pytest.mark.parametrize(("patch", "reason"), [
    ({"question": ""}, "empty"), ({"question": "x" * 300}, None), ({"question": "x" * 301}, "too_long"),
    ({"answer": "x" * 4000}, None), ({"answer": "x" * 4001}, "too_long"), ({"answer": "  "}, "empty"),
    ({"keywords": [f"k{i}" for i in range(20)]}, None), ({"keywords": [f"k{i}" for i in range(21)]}, "too_long"),
    ({"keywords": ["k" * 51]}, "too_long"), ({"entry_id": "999"}, "unknown_entry"),
])
def test_bounds_and_reason_codes(monkeypatch, patch, reason):
    client, _ = client_for(monkeypatch, "afi_agent")
    response = client.post("/dalila/knowledge/edits", json={**BODY, **patch})
    if reason is None:
        assert response.status_code == 201
    else:
        assert (response.status_code, response.json()["detail"]) == (422, {"reason": reason})


def test_undo_unknown_404_and_second_undo_409(monkeypatch):
    client, _ = client_for(monkeypatch, "afi_agent")
    assert client.post("/dalila/knowledge/edits/nope/undo").status_code == 404
    edit_id = client.post("/dalila/knowledge/edits", json=BODY).json()["edit_id"]
    assert client.post(f"/dalila/knowledge/edits/{edit_id}/undo").status_code == 200
    again = client.post(f"/dalila/knowledge/edits/{edit_id}/undo")
    assert (again.status_code, again.json()["detail"]) == (409, {"reason": "already_undone"})


@pytest.mark.parametrize(("limit", "status"), [(0, 422), (1, 200), (200, 200), (201, 422)])
def test_limit_boundaries(monkeypatch, limit, status):
    client, _ = client_for(monkeypatch, "afi_agent")
    assert client.get("/dalila/knowledge/edits", params={"limit": limit}).status_code == status
