"""The briefing route over HTTP: roles, refusals mapped from the contract, request validation. The service is stubbed:
no inference runs here."""
import pytest
from fastapi.testclient import TestClient

from app.access import POLICY
from app.api import app
from modules.identity.contract import SESSION_COOKIE
from modules.identity.testing import signed_in_client, use_memory_identity
from modules.insights import contract as insights
from modules.proc_assistant import contract as assistant
from modules.proc_assistant import service
from modules.proc_assistant.contract import (
    BriefingReply, ReminderAlertNotFound, ReminderNotAllowed, ReminderRejected,
)
from modules.proc_legal_assistant import contract as legal_assistant

URL = "/assistant/briefing"
QUESTION = {"question": "quels marchés sont à risque ?"}


def _reply() -> BriefingReply:
    return BriefingReply(text="Réponse du test.", outcome="answered", language="fr", route="at_risk",
                         model_written=False)


@pytest.fixture
def calls(monkeypatch):
    seen: list[dict] = []

    def stub(request, *, actor_id, actor_roles):
        seen.append({"request": request, "actor_id": actor_id, "actor_roles": actor_roles})
        return _reply()

    monkeypatch.setattr(service, "brief", stub)
    return seen


@pytest.mark.parametrize("role", ["director_general", "procurement_officer", "evaluation_member"])
def test_reading_roles_get_the_briefing(monkeypatch, calls, role):
    client, user = signed_in_client(app, monkeypatch, [role])
    r = client.post(URL, json=QUESTION)
    assert r.status_code == 200 and r.json()["text"] == "Réponse du test."
    assert calls[0]["actor_id"] == user.id and calls[0]["request"].question == QUESTION["question"]
    assert calls[0]["request"].reminder_alert_id is None


def test_english_language_is_accepted(monkeypatch, calls):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    r = client.post(URL, json={"question": "which tenders are at risk?", "language": "en"})
    assert r.status_code == 200
    assert calls[0]["request"].language == "en"


def test_multi_role_account_passes_every_role(monkeypatch, calls):
    client, user = signed_in_client(app, monkeypatch, ["evaluation_member", "procurement_officer", "finance"])
    assert client.post(URL, json={"reminder_alert_id": 3}).status_code == 200
    assert calls[0]["actor_roles"] == frozenset(user.roles) == frozenset(
        {"evaluation_member", "procurement_officer", "finance"})
    assert calls[0]["request"].reminder_alert_id == 3


def test_briefing_risk_readers_equal_policy():
    """The briefing's own copy of RISK_READERS is the roles allowed on the risk route, the dashboard and the legal
    assistant: a role change in one place fails here until the others follow (#162)."""
    assert assistant.RISK_READERS == POLICY[("GET", "/tenders/{n}/risk")]
    assert assistant.RISK_READERS == insights.RISK_READERS == legal_assistant.RISK_READERS
    assert assistant.RISK_READERS == frozenset({"procurement_officer", "committee_secretariat", "director_general"})


@pytest.mark.parametrize("roles", [["finance"], ["director_general"], ["finance", "director_general"]])
def test_briefing_roles_reach_the_contract(monkeypatch, calls, roles):
    client, _ = signed_in_client(app, monkeypatch, roles)
    assert client.post(URL, json=QUESTION).status_code == 200
    assert calls[0]["actor_roles"] == frozenset(roles)


@pytest.mark.parametrize("role", ["super_admin", "dalila_admin", "afi_agent", "legal_admin"])
def test_roles_without_tender_access_get_403(monkeypatch, calls, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    assert client.post(URL, json=QUESTION).status_code == 403
    assert calls == []


def test_no_session_gets_401(monkeypatch, calls):
    use_memory_identity(monkeypatch)  # the unknown cookie is looked up: never rely on another test having migrated identity
    assert TestClient(app).post(URL, json=QUESTION).status_code == 401
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, "not-a-session")
    assert client.post(URL, json=QUESTION).status_code == 401
    assert calls == []


@pytest.mark.parametrize(("exc", "status"), [
    (ReminderNotAllowed, 403), (ReminderAlertNotFound, 404), (ReminderRejected, 409),
])
def test_reminder_refusals_are_mapped_without_data(monkeypatch, exc, status):
    def refuse(request, *, actor_id, actor_roles):
        raise exc("alerte 4242 du marché AO 901")

    monkeypatch.setattr(service, "brief", refuse)
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    r = client.post(URL, json={"reminder_alert_id": 4242})
    assert r.status_code == status
    assert "4242" not in r.text and "901" not in r.text


@pytest.mark.parametrize("body", [
    {"question": "relance", "reminder_alert_id": 1},
    {"topic": "at_risk", "reminder_alert_id": 1},
    {},
    {"language": "fr"},
    {"question": ""},
    {"question": "x" * 4001},
    {"reminder_alert_id": 0},
    {"topic": "unknown"},
    {"question": "ok", "language": "de"},
    {"question": "ok", "extra": 1},
])
def test_invalid_requests_are_422(monkeypatch, calls, body):
    client, _ = signed_in_client(app, monkeypatch, ["director_general"])
    assert client.post(URL, json=body).status_code == 422
    assert calls == []


def test_health_is_ok_and_public():
    r = TestClient(app).get("/health/proc_assistant")
    assert r.status_code == 200 and r.json()["status"] == "ok"
