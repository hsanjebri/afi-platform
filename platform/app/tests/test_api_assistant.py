"""POST /assistant/ask: shape, validation, roles, and the risk sentence shown only to the risk readers."""
from dataclasses import replace
from datetime import datetime

import pytest

from app.access import POLICY
from app.api import app
from modules.agent.contract import AgentReply
from modules.identity.testing import signed_in_client
from modules.proc_legal_assistant import service
from modules.proc_legal_assistant.contract import QUESTION_MAX, RISK_READERS
from modules.proc_legal_assistant.ports import default_ports
from modules.proc_contracts.contract import TenderLot

QUESTION = "Où en est le marché 12 ?"


class Risk:
    risk_display = "12 % (simulé)"


def _runner(spec, request):
    return AgentReply(text="x", outcome="unavailable")


@pytest.fixture
def risk_calls(monkeypatch):
    calls = []

    def tender_risk(n):
        calls.append(n)
        return Risk()

    lot = TenderLot(id="12.1", n=12, lot_index=1, status="published", kind="works", opening=datetime(2026, 3, 2))
    ports = replace(default_ports(), list_texts=lambda: [], get_article=lambda *a, **k: None,
                    get_tender=lambda n: [lot] if n == 12 else [], tender_risk=tender_risk,
                    search=lambda *a, **k: [])
    monkeypatch.setattr(service, "default_ports", lambda: ports)
    monkeypatch.setattr(service, "DEFAULT_RUNNER", _runner)
    return calls


def _client(monkeypatch, *roles):
    return signed_in_client(app, monkeypatch, list(roles))[0]


def _kinds(response):
    return {s["kind"] for s in response.json()["sentences"]}


def test_answer_shape(monkeypatch, risk_calls):
    r = _client(monkeypatch, "procurement_officer").post("/assistant/ask", json={"question": QUESTION})
    assert r.status_code == 200
    body = r.json()
    assert body["outcome"] == "answered" and body["sections"] == ["tender"] and body["level"] == "confidential"
    assert body["notes_status"] == "unavailable" and body["sentences"]


def test_evaluation_member_gets_tender_facts_without_risk(monkeypatch, risk_calls):
    r = _client(monkeypatch, "evaluation_member").post("/assistant/ask", json={"question": QUESTION})
    assert r.status_code == 200
    kinds = _kinds(r)
    assert {"tender_status", "tender_j120"} <= kinds
    assert "tender_risk" not in kinds
    assert risk_calls == []


def test_procurement_officer_gets_risk(monkeypatch, risk_calls):
    r = _client(monkeypatch, "procurement_officer").post("/assistant/ask", json={"question": QUESTION})
    assert "tender_risk" in _kinds(r)
    assert risk_calls == [12]


def test_risk_readers_match_risk_endpoint():
    assert RISK_READERS == POLICY[("GET", "/tenders/{n}/risk")]


def test_question_2001_is_422(monkeypatch, risk_calls):
    client = _client(monkeypatch, "procurement_officer")
    assert client.post("/assistant/ask", json={"question": "a" * (QUESTION_MAX + 1)}).status_code == 422
    assert client.post("/assistant/ask", json={"question": "a" * QUESTION_MAX}).status_code == 200


@pytest.mark.parametrize("payload", [
    {"question": ""}, {"question": QUESTION, "language": "en"}, {"question": QUESTION, "tender": 0},
    {"question": QUESTION, "lot": 0},
])
def test_invalid_body_is_422(monkeypatch, risk_calls, payload):
    assert _client(monkeypatch, "procurement_officer").post("/assistant/ask", json=payload).status_code == 422


def test_legal_admin_is_403(monkeypatch, risk_calls):
    assert _client(monkeypatch, "legal_admin").post("/assistant/ask", json={"question": QUESTION}).status_code == 403


def test_unsigned_is_401(risk_calls):
    from fastapi.testclient import TestClient
    assert TestClient(app, base_url="https://testserver").post(
        "/assistant/ask", json={"question": QUESTION}).status_code == 401
