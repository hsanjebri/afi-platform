"""POST /voice/transcribe (#61): roles, consent header, body checks, and the engine errors as plain statuses."""
import pytest
from fastapi.testclient import TestClient

from app.access import POLICY, READ_TENDERS
from app.api import app
from modules.identity.testing import signed_in_client
from modules.inference import contract as inference
from modules.voice import service as voice_service
from modules.voice.adapters.http import MAX_BODY_BYTES
from modules.voice.audio import pcm_to_wav
from modules.voice.settings import VoiceSettings
from modules.voice.tests.audio_gen import tone
from modules.voice.tests.fakes import patch_detect, patch_inference

PATH = "/voice/transcribe"
HEADERS = {"content-type": "audio/wav", "x-voice-consent": "v1"}


@pytest.fixture(autouse=True)
def voice_settings(monkeypatch):
    monkeypatch.setattr(voice_service, "get_voice_settings",
                        lambda: VoiceSettings(_env_file=None, data_level="internal"))


def clip(ms=600):
    return pcm_to_wav(tone(ms), 16000)


def client(monkeypatch, *roles):
    return signed_in_client(app, monkeypatch, list(roles))[0]


def test_policy_is_the_assistant_readers():
    assert POLICY[("POST", PATH)] == READ_TENDERS


@pytest.mark.parametrize("role", sorted(READ_TENDERS))
def test_every_reader_role_may_speak(monkeypatch, role):
    patch_inference(monkeypatch, text="شنوة المخاطر")
    patch_detect(monkeypatch, "aeb")
    r = client(monkeypatch, role).post(PATH, content=clip(), headers=HEADERS)
    assert r.status_code == 200
    assert r.json() == {"text": "شنوة المخاطر", "language": "aeb", "audio_ms": 600}


@pytest.mark.parametrize("role", ["dalila_admin", "afi_agent", "legal_admin", "super_admin"])
def test_other_roles_are_refused(monkeypatch, role):
    log = patch_inference(monkeypatch)
    r = client(monkeypatch, role).post(PATH, content=clip(), headers=HEADERS)
    assert r.status_code == 403 and log.transcribe_requests == []


def test_anonymous_is_refused(monkeypatch):
    log = patch_inference(monkeypatch)
    assert TestClient(app).post(PATH, content=clip(), headers=HEADERS).status_code == 401
    assert log.transcribe_requests == []


@pytest.mark.parametrize("headers", [{"content-type": "audio/wav"},
                                     {"content-type": "audio/wav", "x-voice-consent": "v0"}])
def test_missing_or_stale_consent_is_428(monkeypatch, headers):
    log = patch_inference(monkeypatch)
    r = client(monkeypatch, "director_general").post(PATH, content=clip(), headers=headers)
    assert r.status_code == 428 and log.transcribe_requests == []


@pytest.mark.parametrize("ctype", ["application/json", "audio/webm", "text/plain", ""])
def test_other_content_types_are_415(monkeypatch, ctype):
    log = patch_inference(monkeypatch)
    r = client(monkeypatch, "director_general").post(PATH, content=clip(),
                                                     headers={"content-type": ctype, "x-voice-consent": "v1"})
    assert r.status_code == 415 and log.transcribe_requests == []


def test_not_a_wav_is_415(monkeypatch):
    patch_inference(monkeypatch)
    r = client(monkeypatch, "director_general").post(PATH, content=b"RIFF-junk", headers=HEADERS)
    assert r.status_code == 415


def test_body_size_boundary(monkeypatch):
    log = patch_inference(monkeypatch)
    c = client(monkeypatch, "director_general")
    assert c.post(PATH, content=b"\0" * (MAX_BODY_BYTES + 1), headers=HEADERS).status_code == 413
    assert log.transcribe_requests == []


def test_longer_than_the_utterance_limit_is_413(monkeypatch):
    patch_inference(monkeypatch)
    monkeypatch.setattr(voice_service, "get_voice_settings",
                        lambda: VoiceSettings(_env_file=None, data_level="internal", max_utterance_s=1))
    r = client(monkeypatch, "director_general").post(PATH, content=clip(ms=1500), headers=HEADERS)
    assert r.status_code == 413


def test_unlabelled_level_is_503_without_detail(monkeypatch):
    patch_inference(monkeypatch, enforce_clearance="internal")
    monkeypatch.setattr(voice_service, "get_voice_settings", lambda: VoiceSettings(_env_file=None))
    r = client(monkeypatch, "director_general").post(PATH, content=clip(), headers=HEADERS)
    assert r.status_code == 503 and "niveau" in r.json()["detail"]


def test_engines_down_is_503(monkeypatch):
    patch_inference(monkeypatch, transcribe_error=inference.NoModelAvailable("voice.transcribe"))
    r = client(monkeypatch, "director_general").post(PATH, content=clip(), headers=HEADERS)
    assert r.status_code == 503


def test_error_bodies_never_carry_the_words(monkeypatch):
    patch_inference(monkeypatch, text="MARKER-WORDS", transcribe_error=inference.NoModelAvailable("x"))
    r = client(monkeypatch, "director_general").post(PATH, content=clip(), headers=HEADERS)
    assert "MARKER-WORDS" not in r.text


# ---- a Dalila visitor (#34) ----

VISITOR = "/voice/visitor/transcribe"
DEVICE = "device-abcdefghijklmnop"


@pytest.fixture
def fresh_limit(monkeypatch):
    from modules.voice.adapters import http as voice_http
    monkeypatch.setattr(voice_http, "VISITOR_LIMIT", voice_http._PerDevice(voice_http.VISITOR_CALLS_PER_MINUTE))


def test_visitor_route_is_public():
    assert POLICY[("POST", VISITOR)] == "public" and POLICY[("POST", "/dalila/conversation/spoken")] == "public"


def test_visitor_needs_no_session_and_the_audit_never_holds_the_device_id(monkeypatch, fresh_limit):
    from modules.audit import contract as audit
    patch_inference(monkeypatch, text="صفاقس")
    patch_detect(monkeypatch, "aeb")
    r = TestClient(app).post(VISITOR, content=clip(), headers={**HEADERS, "x-device-id": DEVICE})
    assert r.status_code == 200 and r.json()["text"] == "صفاقس"
    (entry,) = audit.list_events(target=voice_service.PUSH_TO_TALK_TARGET)
    assert entry.actor.startswith("visitor:") and DEVICE not in entry.model_dump_json()


@pytest.mark.parametrize("device", [None, "short", "has spaces in it!!", "x" * 65])
def test_visitor_device_id_is_checked(monkeypatch, fresh_limit, device):
    log = patch_inference(monkeypatch)
    headers = HEADERS if device is None else {**HEADERS, "x-device-id": device}
    assert TestClient(app).post(VISITOR, content=clip(), headers=headers).status_code == 422
    assert log.transcribe_requests == []


def test_visitor_consent_and_format_are_checked(monkeypatch, fresh_limit):
    log = patch_inference(monkeypatch)
    c = TestClient(app)
    assert c.post(VISITOR, content=clip(), headers={"content-type": "audio/wav", "x-device-id": DEVICE}).status_code == 428
    assert c.post(VISITOR, content=clip(), headers={"content-type": "audio/ogg", "x-voice-consent": "v1",
                                                    "x-device-id": DEVICE}).status_code == 415
    assert log.transcribe_requests == []


def test_visitor_calls_are_limited_per_device(monkeypatch, fresh_limit):
    from modules.voice.adapters.http import VISITOR_CALLS_PER_MINUTE
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    c = TestClient(app)
    codes = [c.post(VISITOR, content=clip(), headers={**HEADERS, "x-device-id": DEVICE}).status_code
             for _ in range(VISITOR_CALLS_PER_MINUTE + 1)]
    assert codes == [200] * VISITOR_CALLS_PER_MINUTE + [429]
    other = c.post(VISITOR, content=clip(), headers={**HEADERS, "x-device-id": "another-device-123456"})
    assert other.status_code == 200


def test_limit_window_slides():
    from modules.voice.adapters.http import _PerDevice
    now = [0.0]
    limit = _PerDevice(2, window_s=60, clock=lambda: now[0])
    assert [limit.allow("d"), limit.allow("d"), limit.allow("d")] == [True, True, False]
    now[0] = 59.9
    assert limit.allow("d") is False
    now[0] = 60.0
    assert limit.allow("d") is True


def test_a_french_second_pass_is_forwarded(monkeypatch):
    log = patch_inference(monkeypatch, text="lis-moi les alertes")
    patch_detect(monkeypatch, "fr")
    r = client(monkeypatch, "director_general").post(PATH, content=clip(), headers={**HEADERS, "x-voice-locale": "fr-FR"})
    assert r.status_code == 200 and r.json()["text"] == "lis-moi les alertes"
    assert log.transcribe_requests[-1].language == "fr-FR"


def test_an_unaccepted_locale_is_422(monkeypatch):
    log = patch_inference(monkeypatch)
    r = client(monkeypatch, "director_general").post(PATH, content=clip(), headers={**HEADERS, "x-voice-locale": "en-US"})
    assert r.status_code == 422 and log.transcribe_requests == []
