"""Internal rules and notes over HTTP: roles, the person from the session, fixed error bodies, the full cycle.
Fictitious note text only."""
import pytest

from fastapi.testclient import TestClient

from app.api import app
from modules.identity import contract
from modules.identity.contract import SESSION_COOKIE
from modules.identity.testing import add_account, use_memory_identity
from modules.proc_legal import contract as legal
from modules.proc_rules.tests.internal_helpers import NOTE, NOTE_TEXT, RULE, note_received

NOTE_URL = "/legal/notes"


def client_for(monkeypatch, *roles):
    """A signed-in client for a person with a real name ("Test User" would be refused as a machine identity)."""
    repo = use_memory_identity(monkeypatch)
    user, password = add_account(repo, list(roles))
    record = repo.get_user(user.id)
    record.user = user.model_copy(update={"display_name": "Amel Ben Salah"})
    grant = contract.login(user.email, password)
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, grant.token)
    return client, record.user


def fingerprint(client) -> str:
    rows = {r["rule_id"]: r for r in client.get("/rules/internal").json()}
    return rows[RULE]["fingerprint"]


def test_cycle_validate_undo_deactivate(monkeypatch):
    note_received()
    c, user = client_for(monkeypatch, "legal_admin")
    assert {r["rule_id"]: r["status"] for r in c.get("/rules/internal").json()}[RULE] != "active"
    r = c.post(f"/rules/internal/{RULE}/validate", json={"fingerprint": fingerprint(c), "reason": "Relue (fictif)"})
    assert r.status_code == 200, r.text
    assert r.json()["decided_by"] == user.display_name and r.json()["role"] == "legal_admin"
    assert {x["rule_id"]: x["status"] for x in c.get("/rules/internal").json()}[RULE] == "active"
    assert c.post(f"/rules/internal/{RULE}/deactivate", json={"reason": "Retrait"}).status_code == 200
    assert c.post(f"/rules/internal/{RULE}/undo", json={"reason": "Annulation"}).status_code == 200
    assert {x["rule_id"]: x["status"] for x in c.get("/rules/internal").json()}[RULE] == "active"
    log = c.get(f"/rules/internal/{RULE}/decisions").json()
    assert [d["action"] for d in log] == ["validate", "deactivate", "undo"]


def test_person_comes_from_the_session_not_the_body(monkeypatch):
    note_received()
    c, _ = client_for(monkeypatch, "director_general")
    r = c.post(f"/rules/internal/{RULE}/validate",
               json={"fingerprint": fingerprint(c), "reason": "x", "decided_by": "Someone Else"})
    assert r.status_code == 422  # extra fields are refused


@pytest.mark.parametrize("role", ["procurement_officer", "committee_secretariat", "technical", "finance"])
def test_other_roles_cannot_decide(monkeypatch, role):
    note_received()
    c, _ = client_for(monkeypatch, role)
    r = c.post(f"/rules/internal/{RULE}/validate", json={"fingerprint": "0" * 64, "reason": "x"})
    assert r.status_code == 403


def test_error_bodies_are_fixed_codes(monkeypatch):
    note_received()
    c, _ = client_for(monkeypatch, "legal_admin")
    r = c.post(f"/rules/internal/{RULE}/validate", json={"fingerprint": "f" * 64, "reason": "Raison secrete"})
    assert r.status_code == 409 and "Raison secrete" not in r.text and "f" * 64 not in r.text
    assert c.post("/rules/internal/unknown_rule/validate", json={"fingerprint": "0" * 64, "reason": "x"}
                  ).status_code == 404
    assert c.post(f"/rules/internal/{RULE}/undo", json={"reason": "x"}).status_code == 409  # nothing to undo
    assert c.post(f"/rules/internal/{RULE}/deactivate", json={"reason": "   "}).status_code == 422


def test_validate_refused_while_note_not_received(monkeypatch):
    legal.add_internal_note(NOTE, "Note fictive (invente)", "legal.admin")
    c, _ = client_for(monkeypatch, "legal_admin")
    r = c.post(f"/rules/internal/{RULE}/validate", json={"fingerprint": fingerprint(c), "reason": "x"})
    assert r.status_code == 409 and "note_not_received" in r.text


def test_notes_are_written_by_legal_admin_only(monkeypatch):
    dg, _ = client_for(monkeypatch, "director_general")
    assert dg.post(NOTE_URL, json={"note_id": "n-1", "title": "Titre fictif"}).status_code == 403
    la, user = client_for(monkeypatch, "legal_admin")
    r = la.post(NOTE_URL, json={"note_id": "n-1", "title": "Titre fictif"})
    assert r.status_code == 201 and r.json()["status"] == "awaiting" and r.json()["recorded_by"] == user.display_name
    assert la.post(NOTE_URL, json={"note_id": "n-1", "title": "Autre"}).status_code == 409
    r = la.post(f"{NOTE_URL}/n-1/receive", json={"received_on": "2020-01-01", "text_hash": legal.hash_note_text(NOTE_TEXT)})
    assert r.status_code == 200 and r.json()["status"] == "received"
    assert la.post(f"{NOTE_URL}/zz/receive", json={"received_on": "2020-01-01", "text_hash": "0" * 64}).status_code == 404
    assert la.post(f"{NOTE_URL}/n-1/receive", json={"received_on": "2999-01-01", "text_hash": "0" * 64}).status_code == 422
    assert [n["note_id"] for n in la.get(NOTE_URL).json()] == ["n-1"]
    assert "text" not in {k for n in la.get(NOTE_URL).json() for k in n}


def test_amendment_routes(monkeypatch):
    from modules.proc_rules.tests.internal_helpers import invented_text
    text_id = invented_text()
    la, _ = client_for(monkeypatch, "legal_admin")
    body = {"from_version": "v1", "to_version": "v2", "kind": "amends"}
    assert la.post(f"/legal/amendments/{text_id}", json=body).status_code == 201
    assert la.post(f"/legal/amendments/{text_id}", json=body).status_code == 409  # duplicate
    assert la.post(f"/legal/amendments/{text_id}", json={**body, "kind": "bogus"}).status_code == 422
    assert la.post(f"/legal/amendments/{text_id}", json={**body, "to_version": "v9"}).status_code == 404
    assert len(la.get(f"/legal/amendments/{text_id}").json()) == 1
    officer, _ = client_for(monkeypatch, "procurement_officer")
    assert officer.post(f"/legal/amendments/{text_id}", json=body).status_code == 403
    assert len(officer.get(f"/legal/amendments/{text_id}").json()) == 1
