"""The conversation reset route over HTTP: it forgets the caller's own conversation only, answers 204 with no body
whatever the id, refuses bad ids and roles. The store is the in-memory one (conftest)."""
import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.identity.testing import signed_in_client
from modules.proc_conversation import contract

URL = "/assistant/conversations/reset"
CONVERSATION_ID = "A" * 22
OTHER_ID = "B" * 22
STATE = contract.ConversationState(tender=12, lot=2)


def _body(assistant: str = "legal", conversation_id: str = CONVERSATION_ID) -> dict:
    return {"assistant": assistant, "conversation_id": conversation_id}


def _remembered(owner: str, assistant: str = "legal", conversation_id: str = CONVERSATION_ID) -> bool:
    return contract.begin(assistant, owner, conversation_id).continued


def test_reset_answers_204_and_forgets(monkeypatch):
    client, user = signed_in_client(app, monkeypatch, ["director_general"])
    contract.save("legal", user.id, CONVERSATION_ID, STATE)
    contract.save("briefing", user.id, CONVERSATION_ID, STATE)
    contract.save("legal", user.id, OTHER_ID, STATE)
    assert _remembered(user.id)
    r = client.post(URL, json=_body("legal"))
    assert r.status_code == 204 and r.content == b""
    assert not _remembered(user.id)
    # only the named assistant and id are cleared
    assert _remembered(user.id, "briefing")
    assert _remembered(user.id, "legal", OTHER_ID)


def test_reset_of_unknown_or_foreign_id_is_204_and_harmless(monkeypatch):
    client, user = signed_in_client(app, monkeypatch, ["director_general"])
    other = "someone-else"
    assert other != user.id
    contract.save("legal", other, CONVERSATION_ID, STATE)
    contract.save("legal", user.id, OTHER_ID, STATE)
    foreign = client.post(URL, json=_body("legal", CONVERSATION_ID))
    unknown = client.post(URL, json=_body("legal", "C" * 22))
    mine = client.post(URL, json=_body("legal", OTHER_ID))
    # the same answer whether the id is foreign, unknown or the caller's own
    assert (foreign.status_code, foreign.content) == (unknown.status_code, unknown.content) == (204, b"")
    assert (mine.status_code, mine.content) == (204, b"")
    assert dict(foreign.headers).keys() == dict(unknown.headers).keys()
    # another user's conversation is untouched
    assert _remembered(other)
    assert not _remembered(user.id, "legal", OTHER_ID)


@pytest.mark.parametrize("conversation_id", ["", "short", "A" * 21, "A" * 23, "A" * 21 + ":", "a/" + "A" * 20])
def test_reset_rejects_bad_id_with_422(monkeypatch, conversation_id):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    assert client.post(URL, json=_body("legal", conversation_id)).status_code == 422


def test_reset_rejects_unknown_assistant_and_missing_fields_with_422(monkeypatch):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    assert client.post(URL, json=_body("voice")).status_code == 422
    assert client.post(URL, json={"assistant": "legal"}).status_code == 422
    assert client.post(URL, json={}).status_code == 422


def test_reset_needs_a_session():
    assert TestClient(app).post(URL, json=_body()).status_code == 401


@pytest.mark.parametrize("role", ["legal_admin", "dalila_admin", "afi_agent", "super_admin"])
def test_reset_forbidden_without_read_role(monkeypatch, role):
    client, user = signed_in_client(app, monkeypatch, [role])
    contract.save("legal", user.id, CONVERSATION_ID, STATE)
    assert client.post(URL, json=_body()).status_code == 403
    assert _remembered(user.id)  # the refused call forgot nothing


@pytest.mark.parametrize("role", ["director_general", "procurement_officer", "evaluation_member", "finance"])
def test_reading_roles_can_reset(monkeypatch, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    assert client.post(URL, json=_body()).status_code == 204


def test_reset_briefing_forgets_only_briefing(monkeypatch):
    client, user = signed_in_client(app, monkeypatch, ["director_general"])
    contract.save("legal", user.id, CONVERSATION_ID, STATE)
    contract.save("briefing", user.id, CONVERSATION_ID, STATE)
    r = client.post(URL, json=_body("briefing"))
    assert r.status_code == 204 and r.content == b""
    assert not _remembered(user.id, "briefing")
    assert _remembered(user.id, "legal")
