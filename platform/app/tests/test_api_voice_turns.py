"""The Director General's push-to-talk turn over HTTP (#61): who may speak, the body limit, the level that no request
can raise, and that nothing is cached. Inference is faked like in test_voice_end_to_end; audio is generated in code."""
import pytest
from fastapi.testclient import TestClient

from app.api import app
from modules.audit import contract as audit
from modules.identity.contract import ROLES
from modules.identity.testing import signed_in_client
from modules.voice import contract as voice
from modules.voice.audio import pcm_to_wav
from modules.voice.settings import get_voice_settings
from modules.voice.tests.audio_gen import tone
from modules.voice.tests.fakes import TRANSCRIPT_TEXT, patch_detect, patch_inference

WAV = {"content-type": "audio/wav", "x-voice-notice": "v1"}
LIMIT = 960044  # 44-byte header + 30 s of 16 kHz mono 16-bit audio


def _wav(ms: int = 600) -> bytes:
    return pcm_to_wav(tone(ms), 16000)


@pytest.fixture(autouse=True)
def _public_voice(monkeypatch):
    monkeypatch.setenv("VOICE_DATA_LEVEL", "public")
    monkeypatch.setenv("VOICE_MAX_UTTERANCE_S", "30")
    get_voice_settings.cache_clear()
    patch_detect(monkeypatch, "fr")
    yield
    get_voice_settings.cache_clear()


@pytest.fixture
def log(monkeypatch):
    return patch_inference(monkeypatch, enforce_clearance="public")


def _director(monkeypatch):
    return signed_in_client(app, monkeypatch, ["director_general"])


def test_director_general_gets_a_transcript(monkeypatch, log):
    client, user = _director(monkeypatch)
    r = client.post("/voice/turns", content=_wav(), headers=WAV)
    assert r.status_code == 200
    assert r.json() == {"outcome": "heard", "text": TRANSCRIPT_TEXT, "language": "fr", "notice": None,
                        "notice_text": None}
    assert [(q.task, q.level) for q in log.transcribe_requests] == [("voice.transcribe", "public")]
    entries = audit.list_events(target=f"voice_actor:{user.id}")  # the actor is the session's user, not the body
    assert [e.action for e in entries] == ["voice.consent_granted"]
    assert TRANSCRIPT_TEXT not in str(entries[0].model_dump())


def test_procurement_officer_is_forbidden(monkeypatch, log):
    client, _ = signed_in_client(app, monkeypatch, ["procurement_officer"])
    assert client.post("/voice/turns", content=_wav(), headers=WAV).status_code == 403
    assert len(log.transcribe_requests) == 0


def test_anonymous_is_refused(log):
    assert TestClient(app).post("/voice/turns", content=_wav(), headers=WAV).status_code == 401
    assert len(log.transcribe_requests) == 0


@pytest.mark.parametrize("role", sorted(set(ROLES) - {"director_general"}))
def test_every_other_role_is_forbidden(monkeypatch, log, role):
    client, _ = signed_in_client(app, monkeypatch, [role])
    assert client.post("/voice/turns", content=_wav(), headers=WAV).status_code == 403
    assert len(log.transcribe_requests) == 0


def test_body_at_the_limit_is_accepted_one_byte_over_is_413(monkeypatch, log):
    assert voice.max_turn_bytes() == LIMIT
    client, _ = _director(monkeypatch)
    at_limit = pcm_to_wav(bytes(2 * 16000 * 30), 16000)
    assert len(at_limit) == LIMIT
    r = client.post("/voice/turns", content=at_limit, headers=WAV)
    assert r.status_code == 200 and r.json()["outcome"] == "heard"
    over = client.post("/voice/turns", content=at_limit + b"\x00", headers=WAV)
    assert over.status_code == 413 and len(log.transcribe_requests) == 1


def test_declared_length_over_the_limit_is_refused_before_reading(monkeypatch, log):
    async def never_read(self):
        raise AssertionError("the body was read")
        yield b""

    monkeypatch.setattr("starlette.requests.Request.stream", never_read)
    client, _ = _director(monkeypatch)
    r = client.post("/voice/turns", content=bytes(LIMIT + 1), headers=WAV)
    assert r.status_code == 413 and len(log.transcribe_requests) == 0


def test_chunked_body_over_the_limit_is_413(monkeypatch, log):
    client, _ = _director(monkeypatch)

    def chunks():  # no Content-Length: the limit is enforced while reading
        for _ in range(LIMIT // 4096 + 2):
            yield bytes(4096)

    r = client.post("/voice/turns", content=chunks(), headers=WAV)
    assert r.status_code == 413 and len(log.transcribe_requests) == 0


def test_non_wav_content_type_is_415(monkeypatch, log):
    client, _ = _director(monkeypatch)
    for content_type in ("application/json", "audio/mpeg", "text/plain", ""):
        r = client.post("/voice/turns", content=_wav(), headers={**WAV, "content-type": content_type})
        assert r.status_code == 415, content_type
    assert len(log.transcribe_requests) == 0


def test_wav_content_type_with_parameters_is_accepted(monkeypatch, log):
    client, _ = _director(monkeypatch)
    r = client.post("/voice/turns", content=_wav(), headers={**WAV, "content-type": "Audio/WAV; charset=binary"})
    assert r.status_code == 200 and r.json()["outcome"] == "heard"


def test_garbage_wav_is_unsupported_audio(monkeypatch, log):
    client, _ = _director(monkeypatch)
    r = client.post("/voice/turns", content=b"this is not a wav", headers=WAV)
    body = r.json()
    assert r.status_code == 200 and body["outcome"] == "unsupported_audio" and body["text"] is None
    assert body["notice"] == "unsupported_audio" and body["notice_text"]
    assert len(log.transcribe_requests) == 0


def test_client_cannot_raise_the_level(monkeypatch, log):
    client, _ = _director(monkeypatch)
    r = client.post("/voice/turns?level=confidential", content=_wav(),
                    headers={**WAV, "x-voice-level": "confidential", "x-data-level": "confidential"})
    assert r.json()["outcome"] == "heard"
    assert [q.level for q in log.transcribe_requests] == ["public"]  # the settings' level, whatever the client sent


def test_unset_level_refuses_whatever_the_client_sends(monkeypatch, log):
    monkeypatch.setenv("VOICE_DATA_LEVEL", "")
    get_voice_settings.cache_clear()
    client, _ = _director(monkeypatch)
    r = client.post("/voice/turns?level=public", content=_wav(), headers={**WAV, "x-voice-level": "public"})
    body = r.json()
    assert r.status_code == 200 and body["outcome"] == "voice_not_allowed" and body["text"] is None
    assert body["notice"] == "voice_not_allowed"
    assert len(log.transcribe_requests) == 0


def test_a_level_above_the_ceiling_is_refused_even_when_configured(monkeypatch, log):
    monkeypatch.setenv("VOICE_DATA_LEVEL", "internal")
    get_voice_settings.cache_clear()
    client, _ = _director(monkeypatch)
    assert client.post("/voice/turns", content=_wav(), headers=WAV).json()["outcome"] == "voice_not_allowed"
    assert len(log.transcribe_requests) == 0


def test_missing_notice_header_is_consent_required(monkeypatch, log):
    client, user = _director(monkeypatch)
    headers = {"content-type": "audio/wav"}
    body = client.post("/voice/turns", content=_wav(), headers=headers).json()
    assert body["outcome"] == "consent_required" and body["notice"] == "consent_required" and body["text"] is None
    assert len(log.transcribe_requests) == 0 and audit.list_events(target=f"voice_actor:{user.id}") == []


def test_response_is_not_cached(monkeypatch, log):
    client, _ = _director(monkeypatch)
    ok = client.post("/voice/turns", content=_wav(), headers=WAV)
    refused = client.post("/voice/turns", content=_wav(), headers={**WAV, "content-type": "text/plain"})
    too_big = client.post("/voice/turns", content=bytes(LIMIT + 1), headers=WAV)
    assert (ok.status_code, refused.status_code, too_big.status_code) == (200, 415, 413)
    assert {ok.headers["cache-control"], refused.headers["cache-control"], too_big.headers["cache-control"]} == {
        "no-store"}
