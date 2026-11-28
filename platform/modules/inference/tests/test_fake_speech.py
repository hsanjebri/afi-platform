"""The fake adapter's speech operations: scripted, in memory, no socket and no file."""
import io
import wave

import pytest

from modules.inference.adapters.base import Budget, ProviderError, SpeakCall, TranscribeCall
from modules.inference.adapters.fake import FakeAdapter

BUDGET = Budget(connect_s=1, read_s=1, deadline=10**12)


def stt(model: str = "stt") -> TranscribeCall:
    return TranscribeCall(model_name=model, audio=b"x", mime_type="audio/wav", language="fr-FR",
                          priority="live", require_local=False)


def tts(model: str = "tts") -> SpeakCall:
    return SpeakCall(model_name=model, text="bonjour", language="fr-FR", voice=None,
                     priority="live", require_local=False)


def test_fake_transcribe_scripted_reply():
    fake = FakeAdapter({"stt": ["reply:hello there", "ok"]})
    assert fake.transcribe(stt(), BUDGET).text == "hello there"
    assert fake.transcribe(stt(), BUDGET).text == "fake transcript"
    assert FakeAdapter().transcribe(stt("other"), BUDGET).text == "fake transcript"
    assert fake.calls[0][:2] == ("transcribe", "stt")
    assert fake.calls[0][3] is False


def test_fake_speak_returns_valid_wav():
    fake = FakeAdapter()
    reply = fake.speak(tts(), BUDGET)
    assert reply.mime_type == "audio/wav"
    with wave.open(io.BytesIO(reply.audio), "rb") as clip:
        assert (clip.getframerate(), clip.getsampwidth(), clip.getnchannels()) == (16000, 2, 1)
        assert clip.getnframes() == 1600
        assert set(clip.readframes(1600)) == {0}
    assert fake.calls[0][:2] == ("speak", "tts")


def test_fake_speech_failure_step():
    fake = FakeAdapter({"stt": ["fail:timeout", "ok"], "tts": ["fail:server"]})
    with pytest.raises(ProviderError) as exc:
        fake.transcribe(stt(), BUDGET)
    assert exc.value.kind == "timeout"
    assert fake.transcribe(stt(), BUDGET).text == "fake transcript"
    with pytest.raises(ProviderError) as exc:
        fake.speak(tts(), BUDGET)
    assert exc.value.kind == "server"
    assert [c[0] for c in fake.calls] == ["transcribe", "transcribe", "speak"]
