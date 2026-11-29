"""The assistant routes: public, 422 on a bad body, 429 past the per-device limit, 428 without voice consent, 204 on
forget, 503 (never 500) on an unexpected failure. `service` is not needed: the contract functions are patched.
Modules may not import the app, so the router runs in a bare FastAPI app; the PUBLIC rows of `app/access.py` are
checked by `app/tests/test_access.py`."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.dalila_assistant import contract
from modules.dalila_assistant.adapters import http
from modules.dalila_assistant.contract import AssistantReply, SpokenAssistantReply
from modules.voice import contract as voice

URL = "/dalila/assistant"
DEVICE = "device-0123456789ab"
OTHER_DEVICE = "device-ba9876543210fe"
CONVERSATION = "a" * 32
NOTICE = "notice-test-v7"

app = FastAPI()
app.include_router(http.router)


def reply(text: str = "Voici la zone.") -> AssistantReply:
    return AssistantReply(conversation_id=CONVERSATION, route="zone_facts", outcome="code_answer", text=text,
                          language="fr", script="latin", model_written=False)


@pytest.fixture(autouse=True)
def fresh_limit():
    http.DEVICE_LIMIT.reset()
    yield
    http.DEVICE_LIMIT.reset()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def calls(monkeypatch):
    """Patch the contract: record every call, answer with a fixed reply."""
    recorded: dict[str, list] = {"ask": [], "forget": [], "synthesize": []}

    def ask(request):
        recorded["ask"].append(request)
        return reply()

    def synthesize(text, language, **kwargs):
        recorded["synthesize"].append(text)
        return None

    monkeypatch.setattr(contract, "ask", ask)
    monkeypatch.setattr(contract, "forget", lambda device_id, conversation_id: recorded["forget"].append(
        (device_id, conversation_id)))
    monkeypatch.setattr(voice, "synthesize", synthesize)
    settings = voice.VoiceSettings(consent_notice_version=NOTICE)
    monkeypatch.setattr(voice, "get_voice_settings", lambda: settings)
    return recorded


def test_ask_answers_without_session(client, calls):
    response = client.post(URL, json={"device_id": DEVICE, "text": "parle-moi de la zone 12", "channel": "web"})
    assert response.status_code == 200
    body = response.json()
    assert body["conversation_id"] == CONVERSATION and body["text"] == "Voici la zone."
    assert set(body) == set(AssistantReply.model_fields)
    [asked] = calls["ask"]
    assert asked.device_id == DEVICE and asked.text == "parle-moi de la zone 12"


@pytest.mark.parametrize("body", [
    {"device_id": DEVICE},
    {"device_id": DEVICE, "text": "lot 12", "choice": "flow:restart"},
    {"device_id": "short", "text": "lot 12"},
    {"device_id": DEVICE, "text": "lot 12", "conversation_id": "not-hex"},
])
def test_bad_body_422(client, calls, body):
    response = client.post(URL, json=body)
    assert response.status_code == 422
    assert calls["ask"] == []


@pytest.mark.parametrize("size, expected", [(500, 200), (501, 422)])
def test_text_length(client, calls, size, expected):
    assert client.post(URL, json={"device_id": DEVICE, "text": "x" * size}).status_code == expected


def test_device_rate_limit_boundary(client, calls):
    for turn in range(http.ASSISTANT_CALLS_PER_MINUTE):
        assert client.post(URL, json={"device_id": DEVICE, "text": f"lot {turn}"}).status_code == 200, turn
    refused = client.post(URL, json={"device_id": DEVICE, "text": "lot 21"})
    assert refused.status_code == 429 and refused.json() == {"error": "rate_limited"}
    assert len(calls["ask"]) == 20 == http.ASSISTANT_CALLS_PER_MINUTE
    assert client.post(URL, json={"device_id": OTHER_DEVICE, "text": "lot 1"}).status_code == 200


def test_spoken_turns_count_against_the_same_limit(client, calls):
    for _ in range(http.ASSISTANT_CALLS_PER_MINUTE):
        client.post(URL, json={"device_id": DEVICE, "text": "lot 1"})
    response = client.post(f"{URL}/spoken", json={"device_id": DEVICE, "transcript": "lot 1"},
                           headers={"X-Voice-Consent": NOTICE})
    assert response.status_code == 429 and response.json() == {"error": "rate_limited"}


def test_limit_window_slides():
    now = [0.0]
    limit = http._PerDevice(2, window_s=60.0, clock=lambda: now[0])
    assert limit.allow("d") and limit.allow("d") and not limit.allow("d")
    now[0] = 60.0
    assert limit.allow("d")


@pytest.mark.parametrize("headers", [{}, {"X-Voice-Consent": "v0"}, {"X-Voice-Consent": ""}])
def test_spoken_without_consent_428(client, calls, headers):
    response = client.post(f"{URL}/spoken", json={"device_id": DEVICE, "transcript": "lot 12"}, headers=headers)
    assert response.status_code == 428 and response.json() == {"error": "consent_required"}
    assert calls["ask"] == [] and calls["synthesize"] == []


def test_spoken_with_consent(client, calls):
    response = client.post(f"{URL}/spoken", json={"device_id": DEVICE, "transcript": "lot 12", "language": "fr"},
                           headers={"X-Voice-Consent": NOTICE})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == set(SpokenAssistantReply.model_fields)
    assert body["reply"]["text"] == "Voici la zone." and body["spoken"] is False
    assert calls["synthesize"] == ["Voici la zone."]
    assert calls["ask"][0].text == "lot 12"


def test_delete_with_a_valid_header_204(client, calls):
    response = client.delete(f"{URL}/{CONVERSATION}", headers={"X-Device-Id": DEVICE})
    assert response.status_code == 204
    assert calls["forget"] == [(DEVICE, CONVERSATION)]


@pytest.mark.parametrize("headers", [{}, {"X-Device-Id": "short"}, {"X-Device-Id": "has space and dots.."}])
def test_delete_with_a_bad_header_422(client, calls, headers):
    assert client.delete(f"{URL}/{CONVERSATION}", headers=headers).status_code == 422
    assert calls["forget"] == []


def test_delete_refuses_a_bad_conversation_id(client, calls):
    assert client.delete(f"{URL}/not-hex", headers={"X-Device-Id": DEVICE}).status_code == 422
    assert calls["forget"] == []


@pytest.mark.parametrize("method, path, kwargs", [
    ("post", URL, {"json": {"device_id": DEVICE, "text": "lot 12"}}),
    ("post", f"{URL}/spoken", {"json": {"device_id": DEVICE, "transcript": "lot 12"},
                                "headers": {"X-Voice-Consent": NOTICE}}),
    ("delete", f"{URL}/{CONVERSATION}", {"headers": {"X-Device-Id": DEVICE}}),
])
def test_unexpected_failure_503(monkeypatch, calls, method, path, kwargs, caplog):
    def boom(*args, **kw):
        raise RuntimeError("secret lot 12 detail")

    for name in ("ask", "forget"):
        monkeypatch.setattr(contract, name, boom)
    client = TestClient(app, raise_server_exceptions=False)
    response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 503 and response.json() == {"error": "unavailable"}
    assert "secret lot 12" not in caplog.text



def test_router_serves_the_three_routes():
    served = {(method, route.path) for route in http.router.routes for method in route.methods}
    assert served == {("POST", "/dalila/assistant"), ("POST", "/dalila/assistant/spoken"),
                      ("DELETE", "/dalila/assistant/{conversation_id}")}
