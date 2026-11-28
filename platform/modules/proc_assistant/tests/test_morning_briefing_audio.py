"""Speaking and delivering the morning briefing (#88): internal TTS, 45-75 s, text-only fallback, no leak."""
import io
import wave

import pytest

from modules.inference import contract as inference
from modules.proc_assistant import morning_briefing as mb
from modules.proc_assistant.contract import BriefingAudio
from modules.proc_assistant.tests.morning_helpers import facts
from modules.proc_contracts import contract as contracts
from modules.voice import contract as voice


def wav(ms: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes(bytes(16000 * ms // 1000 * 2))
    return buffer.getvalue()


def usage() -> inference.CallUsage:
    return inference.CallUsage(provider="azure", model="neural-tts-v1", input_tokens=0, output_tokens=0,
                               cost_usd=0, latency_ms=1, trace_id="test")


def patch_speak(monkeypatch, *, enforce: str | None = None, error: BaseException | None = None,
                ms: int = 40):
    """Replace inference.speak; `enforce` refuses a level above it like an external engine would."""
    requests = []

    def speak(request):
        requests.append(request)
        effective = inference.effective_level(request.level)
        if enforce is not None and inference.DATA_LEVELS.index(effective) > inference.DATA_LEVELS.index(enforce):
            raise inference.PolicyBlocked(request.task, effective, enforce)
        if error is not None:
            raise error
        return inference.Speech(task=request.task, audio=wav(ms), mime_type="audio/wav", usage=usage())

    monkeypatch.setattr(inference, "speak", speak)
    return requests


def fake_synth(monkeypatch, ms: int = 60_000):
    audio = wav(ms)

    def synth(text, language, *, level=None, settings=None, product=None):
        return voice.Synthesis(audio=audio, mime_type="audio/wav", voice_locale="fr-FR")

    monkeypatch.setattr(voice, "synthesize", synth)


class FakeSender:
    channel = "fake"

    def __init__(self, roles=("director_general",)):
        self._roles = frozenset(roles)
        self.documents = []

    def roles(self):
        return self._roles

    def send_document(self, role, filename, data, mime_type, caption):
        self.documents.append((role, filename, data, mime_type, caption))


def test_speak_request_text_equals_briefing_text(monkeypatch):
    requests = patch_speak(monkeypatch, enforce="internal")
    briefing = mb.compose_morning_briefing(facts())
    audio, status = mb.speak_morning_briefing(briefing)
    assert status == "spoken" and audio is not None
    assert requests[0].text == briefing.text and "[CIN]" not in briefing.text


def test_speak_uses_internal_fr_rassed(monkeypatch):
    seen = {}
    audio = wav(60_000)

    def synth(text, language, *, level=None, settings=None, product=None):
        seen.update(text=text, language=language, level=level, product=product)
        return voice.Synthesis(audio=audio, mime_type="audio/wav", voice_locale="fr-FR")

    monkeypatch.setattr(voice, "synthesize", synth)
    mb.speak_morning_briefing(mb.compose_morning_briefing(facts()))
    assert seen["language"] == "fr" and seen["level"] == "internal" and seen["product"] == "rassed"
    assert voice.voice_for("fr", product="rassed") is not None


def test_confidential_level_would_be_refused(monkeypatch):
    patch_speak(monkeypatch, enforce="internal")
    with pytest.raises(inference.PolicyBlocked):
        voice.synthesize("x", "fr", level=None, product="rassed")


@pytest.mark.parametrize("take, status, audio_none", [
    (lambda monkeypatch: monkeypatch.setattr(voice, "synthesize", lambda *a, **k: None), "no_voice", True),
])
def test_no_voice_gives_text_only_delivery(monkeypatch, take, status, audio_none):
    take(monkeypatch)
    audio, got = mb.speak_morning_briefing(mb.compose_morning_briefing(facts()))
    assert audio is None and got == status


def test_policy_blocked_gives_text_only_delivery(monkeypatch):
    def blocked(*args, **kwargs):
        raise inference.PolicyBlocked("voice.speak", "confidential", "internal")

    monkeypatch.setattr(voice, "synthesize", blocked)
    audio, status = mb.speak_morning_briefing(mb.compose_morning_briefing(facts()))
    assert audio is None and status == "refused"


def test_tts_exception_does_not_raise(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(voice, "synthesize", broken)
    audio, status = mb.speak_morning_briefing(mb.compose_morning_briefing(facts()))
    assert audio is None and status == "failed"


@pytest.mark.parametrize("ms, ok", [(44_999, False), (45_000, True), (75_000, True), (75_001, False)])
def test_duration_boundaries(monkeypatch, ms, ok):
    fake_synth(monkeypatch, ms)
    audio, status = mb.speak_morning_briefing(mb.compose_morning_briefing(facts()))
    assert status == "spoken" and audio.duration_ms == ms and audio.duration_ok is ok


def test_report_never_contains_text_or_audio(monkeypatch):
    monkeypatch.setattr(mb, "gather_briefing_facts", lambda as_of=None, settings=None: facts())
    monkeypatch.setattr(mb, "speak_morning_briefing",
                        lambda briefing: (BriefingAudio(audio=b"RIFFsecret", mime_type="audio/wav",
                                                        duration_ms=60_000, duration_ok=True), "spoken"))
    monkeypatch.setattr(contracts, "send_briefing", lambda *a, **k: contracts.BriefingDelivery(
        configured=True, kind="audio", sent=["director_general"]))
    report = mb.run_morning_briefing()
    payload = report.model_dump_json()
    assert "AO 12" not in payload and "RIFF" not in payload and report.audio == "spoken"


def test_delivery_audio_caption_is_briefing_text(monkeypatch):
    monkeypatch.setattr(mb, "gather_briefing_facts", lambda as_of=None, settings=None: facts())
    fake_synth(monkeypatch, 60_000)
    sender = FakeSender()
    report = mb.run_morning_briefing(sender=sender)
    text = mb.compose_morning_briefing(facts()).text
    assert report.delivery.sent == ["director_general"]
    assert sender.documents[0][4] == text and sender.documents[0][2].startswith(b"RIFF")
