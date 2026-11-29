import io
import re
import wave
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.dalila_widget import contract, service, spoken
from modules.dalila_widget.adapters import http
from modules.dalila_widget.limiter import MemoryLimiter
from modules.dalila_widget.models import ConversationAnswer, SpokenConversationAnswer
from modules.dalila_widget.store import MemoryKeyStore
from modules.voice import contract as voice

NOW = datetime(2026, 1, 1, tzinfo=UTC)
ORIGIN = "https://one.example"
DEVICE = "a" * 32
CONVERSATION = "b" * 32
PATH = "/dalila/widget/spoken"
WIDGET_JS = Path(__file__).resolve().parents[4] / "web" / "public" / "widget.js"


def wav_bytes(seconds=0.1) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return out.getvalue()


class Heard:
    def __init__(self, outcome="heard", text="où sont les lots", language="fr"):
        self.outcome, self.text, self.language = outcome, text, language


class SpokenPort:
    def __init__(self, calls):
        self.calls = calls
        self.requests = []

    def answer(self, request):
        raise AssertionError("a spoken turn never uses the written path")

    def answer_spoken(self, request):
        self.calls.append("port")
        self.requests.append(request)
        answer = ConversationAnswer(text="Voici les lots.", language=request.context.language, provisional=True,
                                    answerer="spy", conversation_id=request.conversation_id)
        return SpokenConversationAnswer(answer=answer, audio_b64="QUJD", audio_mime="audio/mpeg")


class WrittenOnlyPort:
    def answer(self, request):
        raise AssertionError("not called")


@pytest.fixture
def env(monkeypatch):
    store, limiter = MemoryKeyStore(), MemoryLimiter(lambda: 1_800_000_001.0)
    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    monkeypatch.setattr(service.audit, "record", lambda event: event)
    calls, transcribe_args = [], []
    state = {"result": Heard()}

    def fake_transcribe(clip, *, actor, notice_version, **kw):
        calls.append("transcribe")
        transcribe_args.append((actor, notice_version))
        return state["result"]

    monkeypatch.setattr(spoken.voice, "transcribe_turn", fake_transcribe)
    port = SpokenPort(calls)
    contract.use_conversation_port(port)
    app = FastAPI()
    app.include_router(http.router)
    issued = contract.issue_site_key(site="One", allowed_origins=[ORIGIN], issued_by="admin",
                                     rate_limit_per_minute=100, now=NOW)
    yield SimpleEnv(TestClient(app), issued.key, port, calls, transcribe_args, state)
    contract.use_conversation_port(None)


class SimpleEnv:
    def __init__(self, client, key, port, calls, transcribe_args, state):
        self.client, self.key, self.port = client, key, port
        self.calls, self.transcribe_args, self.state = calls, transcribe_args, state

    def post(self, *, key="default", origin=ORIGIN, consent="v1", content_type="audio/wav", device=DEVICE,
             body=None, query=""):
        headers = {}
        if key == "default":
            key = self.key
        if key:
            headers["x-dalila-key"] = key
        if origin:
            headers["origin"] = origin
        if consent is not None:
            headers["x-voice-consent"] = consent
        if content_type is not None:
            headers["content-type"] = content_type
        if device is not None:
            headers["x-device-id"] = device
        return self.client.post(PATH + query, content=wav_bytes() if body is None else body, headers=headers)


def test_valid_turn_shape_and_order(env):
    r = env.post(query=f"?lang=ar&conversation_id={CONVERSATION}")
    assert r.status_code == 200
    data = r.json()
    assert data["heard"] == "où sont les lots"
    assert data["answer"]["text"] == "Voici les lots." and data["answer"]["conversation_id"] == CONVERSATION
    assert data["answer"]["provisional"] is True and data["answer"]["citations"] == []
    assert data["audio_b64"] == "QUJD" and data["audio_mime"] == "audio/mpeg"
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert env.calls == ["transcribe", "port"]  # the consent and the transcript come before any port
    request = env.port.requests[0]
    assert request.transcript == "où sont les lots" and request.consent_version == "v1"
    assert request.context.language == "ar" and request.conversation_id == CONVERSATION
    actor, notice = env.transcribe_args[0]
    assert re.fullmatch(r"widget:[0-9a-f]{16}", actor) and DEVICE not in actor and notice == "v1"


def test_language_defaults_to_the_heard_language_then_french(env):
    env.state["result"] = Heard(language="en")
    env.post()
    assert env.port.requests[-1].context.language == "en"
    env.state["result"] = Heard(language="de")
    env.post()
    assert env.port.requests[-1].context.language == "fr"


def test_bad_query_422(env):
    assert env.post(query="?lang=xx").status_code == 422
    assert env.post(query="?conversation_id=nope").status_code == 422
    assert env.calls == []


def test_no_key_401_before_everything(env):
    r = env.post(key=None, consent=None, content_type="text/plain", device=None)
    assert r.status_code == 401 and r.json() == {"error": "missing_key"} and env.calls == []


def test_bad_origin_403_before_consent(env):
    r = env.post(origin="https://other.example", consent=None, content_type="text/plain", device=None)
    assert r.status_code == 403 and r.json() == {"error": "origin_not_allowed"} and env.calls == []


@pytest.mark.parametrize("consent", [None, "", "v0", "V1"])
def test_no_or_wrong_consent_428_before_type_size_device(env, consent):
    r = env.post(consent=consent, content_type="text/plain", device=None, body=b"x" * (voice.max_turn_bytes() + 1))
    assert r.status_code == 428 and r.json() == {"error": "consent_required"}
    assert "access-control-allow-origin" in r.headers and env.calls == []


def test_wrong_type_415_before_size_and_device(env):
    r = env.post(content_type="audio/mpeg", device=None, body=b"x" * (voice.max_turn_bytes() + 1))
    assert r.status_code == 415 and r.json() == {"error": "unsupported_media_type"} and env.calls == []
    assert env.post(content_type=None).status_code == 415


def test_wav_type_with_parameters_is_accepted(env):
    assert env.post(content_type="audio/wav; codecs=1").status_code == 200


def test_one_byte_over_the_cap_413_before_device(env):
    cap = voice.max_turn_bytes()
    r = env.post(device=None, body=b"\x00" * (cap + 1))
    assert r.status_code == 413 and r.json() == {"error": "body_too_large"} and env.calls == []
    # exactly at the cap the size passes (the bytes are then refused as audio or accepted, never as too large)
    assert env.post(body=b"\x00" * cap).status_code != 413


@pytest.mark.parametrize("device", [None, "short", "a" * 65, "a" * 15 + "!", "A" * 15 + " "])
def test_bad_device_id_422(env, device):
    r = env.post(device=device)
    assert r.status_code == 422 and r.json() == {"error": "invalid_device"} and env.calls == []


def test_valid_device_id_bounds(env):
    assert env.post(device="A_-" + "z" * 13).status_code == 200
    assert env.post(device="z" * 64).status_code == 200


def test_unreadable_audio_422_before_transcribe(env):
    r = env.post(body=b"not a wav")
    assert r.status_code == 422 and r.json() == {"error": "unsupported_audio"} and env.calls == []


@pytest.mark.parametrize("outcome", ["nothing_heard", "consent_required", "too_long", "stt_unavailable"])
def test_refusal_outcome_422_and_no_port(env, outcome):
    env.state["result"] = Heard(outcome=outcome, text=None)
    r = env.post()
    assert r.status_code == 422 and r.json() == {"error": outcome}
    assert env.calls == ["transcribe"]


def test_empty_speech_422(env):
    env.state["result"] = Heard(outcome="heard", text="")
    r = env.post()
    assert r.status_code == 422 and r.json() == {"error": "nothing_heard"} and env.calls == ["transcribe"]


def test_port_without_answer_spoken_503(env):
    contract.use_conversation_port(WrittenOnlyPort())
    r = env.post()
    assert r.status_code == 503 and r.json() == {"error": "spoken_unavailable"}
    assert env.calls == ["transcribe"]


def test_port_failure_503_leaks_nothing(env, monkeypatch):
    def boom(request):
        raise RuntimeError("secret où sont les lots")

    monkeypatch.setattr(env.port, "answer_spoken", boom)
    r = env.post()
    assert r.status_code == 503 and r.json() == {"error": "answer_unavailable"} and "secret" not in r.text


def test_rate_limit_429_before_consent(env):
    other = contract.issue_site_key(site="Two", allowed_origins=["https://two.example"], issued_by="admin",
                                    rate_limit_per_minute=1, now=NOW)
    assert env.post(key=other.key, origin="https://two.example").status_code == 200
    r = env.post(key=other.key, origin="https://two.example", consent=None)
    assert r.status_code == 429 and r.json() == {"error": "rate_limited"} and "retry-after" in r.headers


def test_preflight_allows_the_voice_headers(env):
    r = env.client.options(PATH, headers={"origin": ORIGIN})
    assert r.status_code == 204 and r.headers["access-control-allow-origin"] == ORIGIN
    allowed = {h.strip() for h in r.headers["access-control-allow-headers"].split(",")}
    assert {"content-type", "x-dalila-key", "x-voice-consent", "x-device-id"} <= allowed
    assert env.client.options(PATH, headers={"origin": "https://other.example"}).status_code == 403


def test_the_widget_consent_version_is_the_voice_notice_version():
    source = WIDGET_JS.read_text(encoding="utf-8")
    sent = re.search(r'VOICE_NOTICE_VERSION\s*=\s*"([^"]+)"', source)
    assert sent is not None
    assert sent.group(1) == voice.get_voice_settings().consent_notice_version


def test_widget_request_passes_the_conversation_id_through():
    request = http._widget_request({"question": "Quelles zones ?", "conversation_id": CONVERSATION})
    assert request.conversation_id == CONVERSATION and request.channel == "widget"
    assert http._widget_request({"question": "Quelles zones ?"}).conversation_id is None
