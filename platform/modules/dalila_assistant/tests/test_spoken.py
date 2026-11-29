"""The spoken assistant turn: consent first, the same turn on the transcript, audio from exactly the reply text."""
import base64

import pytest

from modules.dalila_assistant import spoken
from modules.dalila_assistant.contract import AssistantReply, AssistantRequest, SpokenAskRequest
from modules.voice import contract as voice

DEVICE = "device-0123456789ab"
CONVERSATION = "c" * 32
NOTICE = "notice-test-v7"
CAP = 600
AUDIO = b"RIFF-fake-audio"


@pytest.fixture(autouse=True)
def voice_settings(monkeypatch):
    settings = voice.VoiceSettings(consent_notice_version=NOTICE, max_reply_chars=CAP)
    monkeypatch.setattr(voice, "get_voice_settings", lambda: settings)
    return settings


class Recorder:
    """A fake `ask` and a fake `synthesize`, recording what each received."""

    def __init__(self, text: str = "Voici la zone.", language: str = "fr", synthesis="audio"):
        self.text, self.language, self.synthesis = text, language, synthesis
        self.asked: list[AssistantRequest] = []
        self.synthesized: list[tuple[str, str, dict]] = []

    def ask(self, request: AssistantRequest) -> AssistantReply:
        self.asked.append(request)
        return AssistantReply(conversation_id=CONVERSATION, route="zone_facts", outcome="answered", text=self.text,
                              language=self.language, script="arabic" if self.language == "ar" else "latin",
                              model_written=True)

    def synthesize(self, text, language, **kwargs):
        self.synthesized.append((text, language, kwargs))
        if isinstance(self.synthesis, Exception):
            raise self.synthesis
        if self.synthesis is None:
            return None
        return voice.Synthesis(audio=AUDIO, mime_type="audio/wav", voice_locale="fr-FR")


def run(recorder: Recorder, monkeypatch, *, consent: str | None = NOTICE, transcript: str = "parle-moi de la zone",
        language=None, channel="web"):
    monkeypatch.setattr(voice, "synthesize", recorder.synthesize)
    request = SpokenAskRequest(device_id=DEVICE, conversation_id=CONVERSATION, transcript=transcript,
                               language=language, channel=channel)
    return spoken.ask_spoken(request, consent_version=consent, ask=recorder.ask)


@pytest.mark.parametrize("text, language", [
    ("  La zone industrielle compte 12 lots libres.  ", "fr"),
    ("المنطقة الصناعية فيها 12 قطعة متاحة.", "ar"),
])
def test_audio_is_the_written_text(monkeypatch, text, language):
    recorder = Recorder(text=text, language=language)
    result = run(recorder, monkeypatch, language=language)
    assert result.reply.text == text  # the written reply is returned unchanged
    assert recorder.synthesized == [(text.strip(), language, {"level": "public", "product": "dalila"})]
    assert result.spoken is True
    assert base64.b64decode(result.audio_b64) == AUDIO and result.audio_mime == "audio/wav"


def test_the_transcript_is_asked_as_typed_text(monkeypatch):
    recorder = Recorder()
    run(recorder, monkeypatch, transcript="  lot 12  ", language="ar", channel="widget")
    [asked] = recorder.asked
    assert (asked.device_id, asked.conversation_id, asked.text, asked.choice, asked.language, asked.channel) == (
        DEVICE, CONVERSATION, "lot 12", None, "ar", "widget")


@pytest.mark.parametrize("consent", [None, "", "v0", NOTICE + " "])
def test_missing_consent_raises_before_ask_and_synthesize(monkeypatch, consent):
    recorder = Recorder()
    with pytest.raises(spoken.ConsentRequired):
        run(recorder, monkeypatch, consent=consent)
    assert recorder.asked == [] and recorder.synthesized == []


@pytest.mark.parametrize("length, speaks", [(CAP, True), (CAP + 1, False)])
def test_voice_cap(monkeypatch, length, speaks):
    recorder = Recorder(text="a" * length)
    result = run(recorder, monkeypatch)
    assert result.spoken is speaks and (result.audio_b64 is not None) is speaks
    assert len(recorder.synthesized) == (1 if speaks else 0)
    assert result.reply.text == "a" * length


def test_blank_reply_is_not_spoken(monkeypatch):
    recorder = Recorder(text="   ")
    result = run(recorder, monkeypatch)
    assert result.spoken is False and recorder.synthesized == []


def test_no_voice_for_the_language_gives_text_only(monkeypatch):
    recorder = Recorder(text="Hier ist die Zone.", language="de", synthesis=None)
    result = run(recorder, monkeypatch, language="de")
    assert len(recorder.synthesized) == 1
    assert (result.spoken, result.audio_b64, result.audio_mime) == (False, None, None)
    assert result.reply.text == "Hier ist die Zone."


def test_synthesis_failure_keeps_the_written_reply(monkeypatch):
    recorder = Recorder(synthesis=RuntimeError("speech provider down"))
    result = run(recorder, monkeypatch)
    assert (result.spoken, result.audio_b64, result.audio_mime) == (False, None, None)
    assert result.reply.text == "Voici la zone."
