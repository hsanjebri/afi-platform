import threading

import pytest
from pydantic import ValidationError

from modules.inference import contract as inference
from modules.language import contract as language_module
from modules.voice import contract as voice
from modules.voice.audio import wav_to_pcm
from modules.voice.tests import fakes
from modules.voice.tests.audio_gen import tone
from modules.voice.settings import VoiceSettings
from modules.voice.voices import load_voices
from modules.voice.tests.fakes import (
    REPLY_TEXT,
    TRANSCRIPT_TEXT,
    BlockingResponder,
    FixedResponder,
    RecordingPublisher,
    clip,
    config,
    make_session,
    patch_detect,
    patch_inference,
    until,
)


def _notice(publisher: RecordingPublisher):
    replies = publisher.of("reply")
    return replies[-1].notice if replies else None


def test_full_turn_transcribes_answers_and_speaks(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch, "fr")
    session, publisher = make_session()
    result = voice.handle_utterance(session, clip())
    assert result.outcome == "spoken" and result.spoken and result.language == "fr"
    assert set(result.timings_ms) == {"stt", "responder", "tts"}
    assert publisher.kinds() == ["transcript", "reply", "play"]
    assert publisher.of("transcript")[0].text == TRANSCRIPT_TEXT
    assert publisher.of("reply")[0].spoken is True and publisher.of("reply")[0].notice is None
    request = log.transcribe_requests[0]
    assert request.task == "voice.transcribe" and request.mime_type == "audio/wav" and request.level == "internal"
    assert log.speak_requests[0].task == "voice.speak"


def test_transcript_published_before_responder_called(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    order = []
    publisher = RecordingPublisher()
    inner = publisher.publish_transcript

    def publish_transcript(msg, *, still_open):
        inner(msg, still_open=still_open)
        order.append("published")

    publisher.publish_transcript = publish_transcript  # type: ignore[method-assign]

    def responder(request):
        order.append("responder")
        return voice.ResponderReply(text=REPLY_TEXT, level="public")

    session, _ = make_session(responder=responder, publisher=publisher)
    voice.handle_utterance(session, clip())
    assert order == ["published", "responder"]


def test_publish_failure_stops_the_turn(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    responder = FixedResponder()
    publisher = RecordingPublisher()
    publisher.fail["transcript"] = RuntimeError("send failed")
    session, _ = make_session(responder=responder, publisher=publisher)
    assert voice.handle_utterance(session, clip()).outcome == "publish_failed"
    assert responder.calls == [] and publisher.kinds() == []

    publisher.fail["transcript"] = voice.TurnCancelled("late")
    assert voice.handle_utterance(session, clip()).outcome == "cancelled"
    assert responder.calls == []
    assert voice.has_consent(session)


def test_end_during_responder_cancels_turn_before_reply(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    release = threading.Event()
    responder = BlockingResponder(release)
    session, publisher = make_session(responder=responder, responder_timeout_s=30)
    box = {}
    thread = threading.Thread(target=lambda: box.update(result=voice.handle_utterance(session, clip())), daemon=True)
    thread.start()
    assert responder.started.wait(5)
    voice.end_session(session, "revoked")
    release.set()
    thread.join(5)
    assert box["result"].outcome == "cancelled"
    assert publisher.kinds() == ["transcript"]
    assert log.speak_requests == []


def test_end_between_reply_and_audio_plays_nothing(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    publisher = RecordingPublisher()
    session, _ = make_session(publisher=publisher)
    publisher.after["play"] = lambda: voice.end_session(session, "revoked")
    assert voice.handle_utterance(session, clip()).outcome == "cancelled"
    assert publisher.kinds() == ["transcript", "reply"]


def test_session_closed_by_publisher_ends_session(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    responder = FixedResponder()
    publisher = RecordingPublisher()
    publisher.fail["transcript"] = voice.SessionClosed("cancellation not confirmed")
    session, _ = make_session(responder=responder, publisher=publisher)
    assert voice.handle_utterance(session, clip()).outcome == "session_closed"
    assert voice.phase(session) == "ended" and session.end_reason == "send_unconfirmed"
    assert responder.calls == []
    assert voice.handle_utterance(session, clip()).outcome == "session_closed"


@pytest.mark.parametrize("rate,accepted", [(8000, True), (16000, True), (24000, False), (48000, False)])
def test_clip_rate_boundaries(monkeypatch, rate, accepted):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    session, publisher = make_session()
    result = voice.handle_utterance(session, fakes.clip(600, rate))
    if accepted:
        assert result.outcome == "spoken"
        assert wav_to_pcm(log.transcribe_requests[0].audio)[1] == rate  # the header carries the clip's own rate
    else:
        assert result.outcome == "unsupported_audio"
        assert log.transcribe_requests == [] and log.speak_requests == []
        assert _notice(publisher) == "unsupported_audio"


def test_too_long_clip_refused_before_inference(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    session, publisher = make_session(max_utterance_s=1)
    assert voice.handle_utterance(session, voice.AudioClip(pcm=tone(1001))).outcome == "too_long"
    assert log.transcribe_requests == [] and _notice(publisher) == "too_long"
    assert voice.handle_utterance(session, voice.AudioClip(pcm=tone(1000))).outcome == "spoken"


def test_empty_audio_boundary(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    session, publisher = make_session()
    assert voice.handle_utterance(session, voice.AudioClip(pcm=b"")).outcome == "empty_audio"
    assert voice.handle_utterance(session, voice.AudioClip(pcm=b"\x00\x01")).outcome == "empty_audio"  # under 1 ms
    assert log.transcribe_requests == [] and publisher.kinds() == []
    assert voice.handle_utterance(session, voice.AudioClip(pcm=tone(1))).outcome == "spoken"


def test_unlabelled_session_gets_voice_not_allowed(monkeypatch):
    log = patch_inference(monkeypatch, enforce_clearance="internal")
    patch_detect(monkeypatch)
    session, publisher = make_session(level=None)
    assert voice.handle_utterance(session, clip()).outcome == "voice_not_allowed"
    assert log.transcribe_requests[0].level is None  # audio with no declared level: inference reads confidential
    assert _notice(publisher) == "voice_not_allowed" and publisher.of("transcript") == []


def test_stt_unavailable(monkeypatch):
    patch_inference(monkeypatch, transcribe_error=inference.NoModelAvailable("none"))
    patch_detect(monkeypatch)
    session, publisher = make_session()
    assert voice.handle_utterance(session, clip()).outcome == "stt_unavailable"
    assert _notice(publisher) == "stt_unavailable"


def test_nothing_heard(monkeypatch):
    patch_inference(monkeypatch, text="   ")
    patch_detect(monkeypatch)
    responder = FixedResponder()
    session, publisher = make_session(responder=responder)
    assert voice.handle_utterance(session, clip()).outcome == "nothing_heard"
    assert _notice(publisher) == "nothing_heard" and responder.calls == []
    assert publisher.of("transcript") == []


def test_responder_timeout_ends_turn(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    release = threading.Event()
    responder = BlockingResponder(release)
    session, publisher = make_session(responder=responder)
    try:
        result = voice.handle_utterance(session, clip())
        assert result.outcome == "responder_timeout"
        assert _notice(publisher) == "responder_timeout" and log.speak_requests == []
        # the turn lock is free again and the abandoned reply is never delivered
        release.set()
        until(lambda: responder.calls == 1)
        assert publisher.kinds() == ["transcript", "reply"]
    finally:
        release.set()


def test_responder_failure(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)

    def broken(request):
        raise RuntimeError("secret reply words")

    session, publisher = make_session(responder=broken)
    assert voice.handle_utterance(session, clip()).outcome == "responder_failed"
    assert _notice(publisher) == "responder_failed"
    blank = FixedResponder(text="  ")
    session, publisher = make_session(responder=blank, session_id="s-blank")
    assert voice.handle_utterance(session, clip()).outcome == "responder_failed"


def test_reply_spoken_verbatim(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    text = "Le délai est de 12 jours, soit 3,5 % ; ٢٠٢٦  TND 1500.50"
    session, publisher = make_session(responder=FixedResponder(text=text))
    assert voice.handle_utterance(session, clip()).outcome == "spoken"
    assert publisher.of("reply")[0].text == text
    assert log.speak_requests[0].text == text
    assert publisher.of("play")[0][1] == "audio/wav"


@pytest.mark.parametrize("lang,locale,name", [
    ("fr", "fr-FR", "fr-FR-DeniseNeural"), ("ar", "ar-SA", "ar-SA-ZariyahNeural"),
    ("aeb", "ar-TN", "ar-TN-ReemNeural"), ("en", "en-US", "en-US-JennyNeural")])
def test_reply_spoken_in_detected_language(monkeypatch, lang, locale, name):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch, lang)
    session, _ = make_session()
    result = voice.handle_utterance(session, clip())
    assert result.outcome == "spoken" and result.language == lang
    assert (log.speak_requests[0].language, log.speak_requests[0].voice) == (locale, name)


@pytest.mark.parametrize("product,lang,name", [
    ("rassed", "aeb", "ar-TN-HediNeural"), ("dalila", "aeb", "ar-TN-ReemNeural"),
    ("rassed", "fr", "fr-FR-DeniseNeural"), ("dalila", "fr", "fr-FR-DeniseNeural")])
def test_session_product_picks_its_voice(monkeypatch, product, lang, name):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch, lang)
    session, _ = make_session(product=product)
    assert voice.handle_utterance(session, clip()).outcome == "spoken"
    assert log.speak_requests[0].voice == name


@pytest.mark.parametrize("product,name", [("rassed", "ar-TN-HediNeural"), ("dalila", "ar-TN-ReemNeural"),
                                          (None, "ar-TN-ReemNeural")])
def test_voice_for_and_synthesize_take_the_product(monkeypatch, product, name):
    log = patch_inference(monkeypatch)
    settings = VoiceSettings(_env_file=None)
    assert voice.voice_for("aeb", settings, product=product).voice == name
    assert voice.synthesize("مرحبا", "aeb", level="internal", settings=settings, product=product) is not None
    assert log.speak_requests[-1].voice == name


def test_unknown_session_product_refused():
    with pytest.raises(ValidationError):
        config(product="mobile")


@pytest.mark.parametrize("lang", ["de", "tr", "arq", "ayl"])
def test_language_without_voice_falls_back_to_text(monkeypatch, lang):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch, lang)
    session, publisher = make_session()
    result = voice.handle_utterance(session, clip())
    assert result.outcome == "text_only" and not result.spoken
    assert log.speak_requests == [] and publisher.kinds() == ["transcript", "reply"]
    reply = publisher.of("reply")[0]
    assert reply.notice == "no_voice_for_language" and reply.text == REPLY_TEXT and reply.spoken is False


def test_no_detected_language_falls_back_to_text(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch, None)
    session, publisher = make_session()
    assert voice.handle_utterance(session, clip()).outcome == "text_only"
    assert log.speak_requests == [] and _notice(publisher) == "no_voice_for_language"


def test_reply_length_boundary(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    session, publisher = make_session(responder=FixedResponder(text="x" * 10), max_reply_chars=10)
    assert voice.handle_utterance(session, clip()).outcome == "spoken"
    session, publisher = make_session(responder=FixedResponder(text="x" * 11), max_reply_chars=10,
                                      session_id="s-long")
    assert voice.handle_utterance(session, clip()).outcome == "text_only"
    assert _notice(publisher) == "too_long_to_speak" and len(log.speak_requests) == 1


@pytest.mark.parametrize("session_level,reply_level,expected", [
    ("public", "public", "public"), ("public", "internal", "internal"), ("internal", "public", "internal"),
    ("public", "confidential", "confidential"), ("internal", "personal", "personal"),
    ("public", None, "confidential"), (None, "public", "confidential"), (None, None, "confidential")])
def test_speak_level_is_stricter_of_session_and_reply(monkeypatch, session_level, reply_level, expected):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    session, _ = make_session(level=session_level, responder=FixedResponder(level=reply_level))
    voice.handle_utterance(session, clip())
    assert log.speak_requests[0].level == expected


def test_undeclared_reply_level_is_shown_but_never_spoken(monkeypatch):
    log = patch_inference(monkeypatch, enforce_clearance="internal")
    patch_detect(monkeypatch)
    session, publisher = make_session(responder=FixedResponder(level=None))
    result = voice.handle_utterance(session, clip())
    assert result.outcome == "text_only"
    assert publisher.kinds() == ["transcript", "reply"] and publisher.of("reply")[0].text == REPLY_TEXT
    assert _notice(publisher) == "speech_unavailable"
    assert log.speak_requests[0].level == "confidential"


def test_speech_failure_falls_back_to_text(monkeypatch):
    patch_inference(monkeypatch, speak_error=inference.NoModelAvailable("none"))
    patch_detect(monkeypatch)
    session, publisher = make_session()
    assert voice.handle_utterance(session, clip()).outcome == "text_only"
    assert publisher.kinds() == ["transcript", "reply"] and _notice(publisher) == "speech_unavailable"


def test_concurrent_turn_is_busy(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    release = threading.Event()
    responder = BlockingResponder(release)
    session, publisher = make_session(responder=responder, responder_timeout_s=30)
    box = {}
    thread = threading.Thread(target=lambda: box.update(result=voice.handle_utterance(session, clip())), daemon=True)
    thread.start()
    assert responder.started.wait(5)
    assert voice.handle_utterance(session, clip()).outcome == "busy"
    assert len(log.transcribe_requests) == 1
    release.set()
    thread.join(5)
    assert box["result"].outcome == "spoken"


def test_language_detection_failure_logs_the_class_name_only(monkeypatch, caplog):
    patch_inference(monkeypatch)

    def failing(text, *, level=None, use_model=True):
        raise ValueError(text)  # the message is the transcript

    monkeypatch.setattr(language_module, "detect", failing)
    session, _ = make_session()
    result = voice.handle_utterance(session, clip())
    assert result.outcome == "text_only" and result.language is None
    assert "ValueError" in caplog.text
    assert all(TRANSCRIPT_TEXT not in record.getMessage() and TRANSCRIPT_TEXT not in str(record.__dict__)
               for record in caplog.records)


# -- the Tapra derja fallback voice (#197) --------------------------------------------------------


@pytest.mark.parametrize("product,tapra", [("rassed", "youssef"), ("dalila", "zeineb"), (None, "zeineb")])
def test_synthesize_passes_provider_voices_for_product(monkeypatch, product, tapra):
    log = patch_inference(monkeypatch)
    settings = VoiceSettings(_env_file=None)
    assert voice.synthesize("مرحبا", "aeb", level="internal", settings=settings, product=product) is not None
    assert log.speak_requests[-1].provider_voices == {"tapra": tapra}


@pytest.mark.parametrize("product", [None, "rassed", "dalila"])
@pytest.mark.parametrize("language", ["fr", "ar", "en"])
def test_synthesize_passes_openai_voice_to_speak_request(monkeypatch, product, language):
    log = patch_inference(monkeypatch)
    settings = VoiceSettings(_env_file=None)
    text = {"fr": "Bonjour", "ar": "مرحبا", "en": "Hello"}[language]
    assert voice.synthesize(text, language, level="internal", settings=settings, product=product) is not None
    choice = load_voices(product=product)[language]
    request = log.speak_requests[-1]
    assert request.voice == choice.voice
    assert request.provider_voices == {"openai": choice.provider_voices["openai"]}


def test_policy_blocked_speak_is_speech_unavailable(monkeypatch):
    log = patch_inference(monkeypatch, enforce_clearance="internal")
    patch_detect(monkeypatch, "aeb")
    session, publisher = make_session(responder=FixedResponder(level="confidential"))
    result = voice.handle_utterance(session, clip())
    assert result.outcome == "text_only" and not result.spoken
    assert _notice(publisher) == "speech_unavailable"  # today's behaviour, not voice_not_allowed
    assert log.speak_requests[0].level == "confidential"
