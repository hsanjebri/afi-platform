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
