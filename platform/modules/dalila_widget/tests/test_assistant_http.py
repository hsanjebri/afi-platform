"""The widget route answered by the real assistant: the conversation id sent comes back unchanged and the guided
step is kept, so a typed answer (« 1000 », « Kasserine ») reaches the step that asked. Only contracts are patched:
the guided conversation; the assistant state lives in the platform Redis under a key made for the test."""
import hashlib
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.dalila_assistant import contract as assistant
from modules.dalila_conversation import contract as conversation
from modules.dalila_conversation.contract import ConverseReply
from modules.dalila_widget import contract, service
from modules.dalila_widget.adapters import http
from modules.dalila_widget.limiter import MemoryLimiter
from modules.dalila_widget.store import MemoryKeyStore

ORIGIN = "https://one.example"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
GUIDED_ID = "b" * 32


def guided(step: str) -> ConverseReply:
    return ConverseReply(conversation_id=GUIDED_ID, step=step, text=f"Question de l'étape {step}.", language="fr",
                         choices=[], ranked=[], candidates=0, outcome="question", model_written=False,
                         grounding_problems=[], simulated=False)


@pytest.fixture
def widget(monkeypatch):
    store, limiter = MemoryKeyStore(), MemoryLimiter(lambda: 1_800_000_001.0)
    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    monkeypatch.setattr(service.audit, "record", lambda event: event)
    monkeypatch.setattr(http, "get_settings", lambda: SimpleNamespace(max_body_bytes=4000))
    sent: list = []
    monkeypatch.setattr(conversation, "converse", lambda request: sent.append(request) or guided("area"))
    monkeypatch.setattr(conversation, "forget", lambda device_id, conversation_id: None)
    contract.use_conversation_port(assistant.widget_port())
    app = FastAPI()
    app.include_router(http.router)
    key = contract.issue_site_key(site="One", allowed_origins=[ORIGIN], issued_by="admin", now=NOW).key
    client = TestClient(app)
    seen: list[str] = []

    def post(question, conversation_id=None):
        body = {"question": question, "context": {"language": "fr"}}
        if conversation_id is not None:
            body["conversation_id"] = conversation_id
        reply = client.post("/dalila/widget/ask", json=body, headers={"x-dalila-key": key, "origin": ORIGIN})
        if reply.status_code == 200:
            seen.append(reply.json()["conversation_id"])
        return reply

    yield post, sent
    contract.use_conversation_port(None)
    for cid in set(seen):   # the assistant state of this test goes with it
        assistant.forget("widget_" + hashlib.sha256(cid.encode()).hexdigest()[:24], cid)


def test_the_conversation_id_and_the_guided_step_survive_the_widget_turns(widget):
    post, sent = widget
    first = post("Je cherche un terrain").json()
    second = post("1000", conversation_id=first["conversation_id"]).json()
    third = post("Kasserine", conversation_id=second["conversation_id"]).json()
    assert len(first["conversation_id"]) == 32
    assert second["conversation_id"] == third["conversation_id"] == first["conversation_id"]
    assert [(r.conversation_id, r.text) for r in sent[1:]] == [(GUIDED_ID, "1000"), (GUIDED_ID, "Kasserine")]
    assert "n'ai pas bien compris" not in second["text"] + third["text"]
