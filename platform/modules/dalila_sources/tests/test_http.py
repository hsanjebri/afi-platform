"""The review router, with the contract functions replaced by fakes."""
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from modules.dalila_sources import contract
from modules.dalila_sources.adapters.http import router

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
SECRET = "PAGE-TEXT-MARKER"


def _summary(state="flagged", **over) -> contract.DocumentSummary:
    data = dict(
        id="d1", source_id="s1", fetched_url="https://example.invalid/a", title="Titre", body_sha256="a" * 64,
        content_sha256="b" * 64, char_count=10, fetched_at=NOW, final_url="https://example.invalid/a", state=state,
        current=True, in_retrieval=False, gate_version="1", findings=[], review_round=1, open_findings=[],
        last_decision=None,
    )
    data.update(over)
    return contract.DocumentSummary(**data)


def _detail(text="<b>bonjour</b>") -> contract.DocumentDetail:
    return contract.DocumentDetail(**_summary().model_dump(), text=text, source_text=None, decisions=[])


def _result(indexed=True, outcome="indexed") -> contract.DecisionResult:
    return contract.DecisionResult(document=_summary("ready"), indexed=indexed, index_outcome=outcome)


def _app(user) -> TestClient:
    app = FastAPI()

    @app.middleware("http")
    async def set_user(request: Request, call_next):
        if user is not None:
            request.state.user = user
        return await call_next(request)

    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def client() -> TestClient:
    return _app(SimpleNamespace(id="user-7", display_name="Agent Test"))


def test_lists_flagged_by_default(client, monkeypatch):
    seen = {}

    def fake(state, limit):
        seen["args"] = (state, limit)
        return [_summary()]

    monkeypatch.setattr(contract, "list_documents", fake)
    response = client.get("/dalila/sources/documents")
    assert response.status_code == 200
    assert seen["args"] == ("flagged", 50)
    assert response.json()[0]["id"] == "d1"
    client.get("/dalila/sources/documents?state=rejected&limit=7")
    assert seen["args"] == ("rejected", 7)


def test_lists_sources_and_runs(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(contract, "list_sources", lambda: [])
    monkeypatch.setattr(contract, "list_runs", lambda limit: seen.setdefault("limit", limit) and [])
    assert client.get("/dalila/sources").json() == []
    assert client.get("/dalila/sources/runs").status_code == 200
    assert seen["limit"] == 20


def test_document_detail_and_404(client, monkeypatch):
    def fake(document_id):
        if document_id == "missing":
            raise contract.DocumentNotFound(f"missing {SECRET}")
        return _detail()

    monkeypatch.setattr(contract, "get_document", fake)
    ok = client.get("/dalila/sources/documents/d1")
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("application/json")  # data, never rendered as HTML
    assert ok.json()["text"] == "<b>bonjour</b>"
    gone = client.get("/dalila/sources/documents/missing")
    assert gone.status_code == 404
    assert SECRET not in gone.text


def test_decision_uses_signed_in_user(client, monkeypatch):
    calls = []
    monkeypatch.setattr(contract, "decide_document", lambda *args: calls.append(args) or _result())
    response = client.post("/dalila/sources/documents/d1/decision", json={"decision": "confirmed"})
    assert response.status_code == 200
    assert calls == [("d1", "confirmed", "user-7")]
    forged = client.post("/dalila/sources/documents/d1/decision", json={"decision": "confirmed", "decided_by": "boss"})
    assert forged.status_code == 422
    assert calls == [("d1", "confirmed", "user-7")]
    assert client.post("/dalila/sources/documents/d1/decision", json={"decision": "maybe"}).status_code == 422


def test_decision_with_index_failure_is_200(client, monkeypatch):
    monkeypatch.setattr(contract, "decide_document", lambda *a: _result(False, "index_failed"))
    response = client.post("/dalila/sources/documents/d1/decision", json={"decision": "confirmed"})
    assert response.status_code == 200
    assert response.json()["indexed"] is False
    assert response.json()["index_outcome"] == "index_failed"


@pytest.mark.parametrize("reason", ["already_decided", "superseded", "inactive", "not_flagged"])
def test_decision_conflict_is_409(client, monkeypatch, reason):
    def fake(*args):
        raise contract.DecisionConflict(reason)

    monkeypatch.setattr(contract, "decide_document", fake)
    response = client.post("/dalila/sources/documents/d1/decision", json={"decision": "rejected"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == reason


def test_decision_not_found_is_404(client, monkeypatch):
    def fake(*args):
        raise contract.DocumentNotFound("x")

    monkeypatch.setattr(contract, "decide_document", fake)
    assert client.post("/dalila/sources/documents/d1/decision", json={"decision": "rejected"}).status_code == 404


def test_audit_failure_is_503(client, monkeypatch):
    def fake(*args):
        raise contract.DecisionNotRecorded(SECRET)

    monkeypatch.setattr(contract, "decide_document", fake)
    response = client.post("/dalila/sources/documents/d1/decision", json={"decision": "confirmed"})
    assert response.status_code == 503
    assert response.json()["detail"] == "Décision non enregistrée : journal d'audit indisponible."
    assert SECRET not in response.text


def test_decision_without_user_is_401(monkeypatch):
    calls = []
    monkeypatch.setattr(contract, "decide_document", lambda *args: calls.append(args) or _result())
    response = _app(None).post("/dalila/sources/documents/d1/decision", json={"decision": "confirmed"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Session requise."
    assert calls == []


def test_limit_bounds_are_422(client, monkeypatch):
    monkeypatch.setattr(contract, "list_runs", lambda limit: [])
    monkeypatch.setattr(contract, "list_documents", lambda state, limit: [])
    for url in (
        "/dalila/sources/runs?limit=0", "/dalila/sources/runs?limit=101",
        "/dalila/sources/documents?limit=0", "/dalila/sources/documents?limit=201",
        "/dalila/sources/documents?state=bogus",
    ):
        assert client.get(url).status_code == 422, url
    assert client.get("/dalila/sources/runs?limit=100").status_code == 200
    assert client.get("/dalila/sources/documents?limit=200").status_code == 200


def test_routes_are_the_five_and_never_run_a_fetch(client, monkeypatch):
    routes = sorted((m, r.path) for r in router.routes if isinstance(r, APIRoute) for m in r.methods)
    assert routes == [
        ("GET", "/dalila/sources"), ("GET", "/dalila/sources/documents"),
        ("GET", "/dalila/sources/documents/{document_id}"), ("GET", "/dalila/sources/runs"),
        ("POST", "/dalila/sources/documents/{document_id}/decision"),
    ]

    def boom(*args, **kwargs):
        raise AssertionError("a route started a run")

    monkeypatch.setattr(contract, "run_sources", boom)
    monkeypatch.setattr(contract, "list_sources", lambda: [])
    monkeypatch.setattr(contract, "decide_document", lambda *a: _result())
    assert client.get("/dalila/sources").status_code == 200
    assert client.post("/dalila/sources/documents/d1/decision", json={"decision": "confirmed"}).status_code == 200
