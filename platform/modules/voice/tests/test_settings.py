import logging

import pytest
from pydantic import ValidationError

from modules.voice.settings import VoiceSettings, get_voice_settings
from modules.voice.voices import DEFAULT_VOICES_FILE

ENV_NAMES = [
    "VOICE_KEEP_AUDIO", "VOICE_DATA_LEVEL", "VOICE_RECOGNITION_LOCALE", "VOICE_MAX_UTTERANCE_S",
    "VOICE_MIN_SPEECH_MS", "VOICE_END_SILENCE_MS", "VOICE_ENERGY_THRESHOLD", "VOICE_RESPONDER_TIMEOUT_S",
    "VOICE_PUBLISH_TIMEOUT_S", "VOICE_CANCEL_GRACE_S", "VOICE_CONSENT_TIMEOUT_S", "VOICE_MAX_REPLY_CHARS", "VOICE_STT_TASK",
    "VOICE_TTS_TASK", "VOICE_CONSENT_NOTICE_VERSION", "VOICE_VOICES_FILE", "VOICE_LIVEKIT_URL",
    "VOICE_LIVEKIT_API_KEY", "VOICE_LIVEKIT_API_SECRET", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    get_voice_settings.cache_clear()
    yield
    get_voice_settings.cache_clear()


def make(**kwargs) -> VoiceSettings:
    return VoiceSettings(_env_file=None, **kwargs)


def test_keep_audio_cannot_be_enabled(monkeypatch):
    assert make().keep_audio is False
    with pytest.raises(ValidationError):
        make(keep_audio=True)
    monkeypatch.setenv("VOICE_KEEP_AUDIO", "true")
    with pytest.raises(ValidationError):
        make()
    monkeypatch.setenv("VOICE_KEEP_AUDIO", "false")
    assert make().keep_audio is False


def test_blank_values_are_unset(monkeypatch):
    blanks = {
        "VOICE_KEEP_AUDIO": "", "VOICE_DATA_LEVEL": " ", "VOICE_RECOGNITION_LOCALE": "", "VOICE_MAX_UTTERANCE_S": "  ",
        "VOICE_MIN_SPEECH_MS": "", "VOICE_END_SILENCE_MS": "", "VOICE_ENERGY_THRESHOLD": "",
        "VOICE_RESPONDER_TIMEOUT_S": "", "VOICE_PUBLISH_TIMEOUT_S": "", "VOICE_CANCEL_GRACE_S": "", "VOICE_CONSENT_TIMEOUT_S": " ",
        "VOICE_MAX_REPLY_CHARS": "", "VOICE_STT_TASK": "", "VOICE_TTS_TASK": "",
        "VOICE_CONSENT_NOTICE_VERSION": "", "VOICE_VOICES_FILE": "", "VOICE_LIVEKIT_URL": "",
        "VOICE_LIVEKIT_API_KEY": "\t", "VOICE_LIVEKIT_API_SECRET": "",
    }
    for name, value in blanks.items():
        monkeypatch.setenv(name, value)
    blank = make()
    monkeypatch.undo()
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    assert blank == make()
    assert blank.data_level is None
    assert blank.livekit_url is None and blank.livekit_api_key is None and blank.livekit_api_secret is None
    # blank through init arguments too, and through the unprefixed names
    monkeypatch.setenv("LIVEKIT_URL", "")
    monkeypatch.setenv("LIVEKIT_API_KEY", " ")
    assert make(max_utterance_s=" ", livekit_api_secret="").livekit_url is None
    assert make().livekit_api_key is None


def test_defaults():
    s = make()
    assert s.keep_audio is False and s.data_level is None
    assert s.recognition_locale == "ar-TN"
    assert (s.max_utterance_s, s.min_speech_ms, s.end_silence_ms, s.energy_threshold) == (30, 300, 700, 500)
    assert (s.responder_timeout_s, s.publish_timeout_s, s.cancel_grace_s) == (20, 5, 2)
    assert s.consent_timeout_s == 10
    assert s.max_reply_chars == 600
    assert (s.stt_task, s.tts_task) == ("voice.transcribe", "voice.speak")
    assert s.consent_notice_version == "v1"
    assert s.voices_file == DEFAULT_VOICES_FILE
    assert s.livekit_url is None and s.livekit_api_key is None and s.livekit_api_secret is None
    assert get_voice_settings() is get_voice_settings()
    with pytest.raises(ValidationError):
        make(recognition_locale="arabic")
    for field, ok, bad in (("max_reply_chars", (1, 4000), (0, 4001)), ("data_level", ("personal",), ("secret",))):
        for value in ok:
            make(**{field: value})
        for value in bad:
            with pytest.raises(ValidationError):
                make(**{field: value})


def _bounds(field, lo_excl, hi_incl, eps):
    make(**{field: lo_excl + eps})
    make(**{field: hi_incl})
    for bad in (lo_excl, lo_excl - eps, hi_incl + eps):
        with pytest.raises(ValidationError):
            make(**{field: bad})


def test_max_utterance_bounds():
    _bounds("max_utterance_s", 0.5, 55, 0.01)


def test_cancel_grace_bounds():
    _bounds("cancel_grace_s", 0, 10, 0.01)
    _bounds("responder_timeout_s", 0, 120, 0.01)
    _bounds("publish_timeout_s", 0, 30, 0.01)


def test_consent_timeout_bounds_and_blank(monkeypatch):
    _bounds("consent_timeout_s", 0, 60, 0.01)
    monkeypatch.setenv("VOICE_CONSENT_TIMEOUT_S", "")
    assert make().consent_timeout_s == 10
    assert make(consent_timeout_s=" ").consent_timeout_s == 10


def test_livekit_secrets_not_in_repr(caplog):
    caplog.set_level(logging.DEBUG)
    s = make(livekit_url="wss://lk.example", livekit_api_key="KEY-abc123", livekit_api_secret="SECRET-xyz789")
    for text in (repr(s), str(s), repr(s.livekit_api_key), str(s.livekit_api_secret), repr(s.model_dump())):
        assert "KEY-abc123" not in text and "SECRET-xyz789" not in text
    assert s.livekit_api_key.get_secret_value() == "KEY-abc123"
    assert "SECRET-xyz789" not in caplog.text and "KEY-abc123" not in caplog.text


def test_unprefixed_livekit_aliases(monkeypatch):
    monkeypatch.setenv("LIVEKIT_URL", "wss://plain.example")
    monkeypatch.setenv("LIVEKIT_API_KEY", "k1")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "s1")
    s = make()
    assert (s.livekit_url, s.livekit_api_key.get_secret_value(), s.livekit_api_secret.get_secret_value()) == (
        "wss://plain.example", "k1", "s1",
    )
    monkeypatch.setenv("VOICE_LIVEKIT_URL", "wss://prefixed.example")
    monkeypatch.setenv("VOICE_LIVEKIT_API_KEY", "k2")
    s = make()
    assert s.livekit_url == "wss://prefixed.example" and s.livekit_api_key.get_secret_value() == "k2"
    assert make(livekit_url="wss://by-name.example").livekit_url == "wss://by-name.example"
