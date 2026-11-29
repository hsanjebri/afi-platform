"""Push to talk (#61): consent first, the clip checked before any engine call, one consent entry per person and day."""
import pytest

from modules.audit import contract as audit
from modules.inference import contract as inference
from modules.voice import contract as voice
from modules.voice import service
from modules.voice.audio import pcm_to_wav
from modules.voice.settings import VoiceSettings
from modules.voice.tests.audio_gen import tone
from modules.voice.tests.fakes import TRANSCRIPT_TEXT, patch_detect, patch_inference

ACTOR = "user-dg-1"


def settings(**kw):
    return VoiceSettings(_env_file=None, **{"data_level": "internal", **kw})


def wav(ms=800, rate=16000):
    return pcm_to_wav(tone(ms, sample_rate=rate), rate)


def talk(clip=None, *, notice="v1", actor=ACTOR, **kw):
    return voice.push_to_talk(wav() if clip is None else clip, actor=actor, notice_version=notice,
                              settings=settings(**kw))


def consents():
    return [e for e in audit.list_events(target=service.PUSH_TO_TALK_TARGET)]


def test_turn_returns_the_transcript_and_language(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch, "aeb")
    reply = talk()
    assert reply.text == TRANSCRIPT_TEXT.strip() and reply.language == "aeb" and reply.audio_ms == 800
    (request,) = log.transcribe_requests
    assert request.task == "voice.transcribe" and request.mime_type == "audio/wav"
    assert request.level == "internal" and request.language == "ar-TN"


@pytest.mark.parametrize("notice", [None, "", "v0", "v2"])
def test_no_or_wrong_consent_refuses_before_anything(monkeypatch, notice):
    log = patch_inference(monkeypatch)
    with pytest.raises(voice.ConsentNotRecorded):
        talk(notice=notice)
    assert log.transcribe_requests == [] and consents() == []


def test_consent_follows_the_configured_notice_version(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    assert talk(notice="v7", consent_notice_version="v7").text
    with pytest.raises(voice.ConsentNotRecorded):
        talk(notice="v1", consent_notice_version="v7")


def test_one_consent_entry_per_person_and_day(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    talk()
    talk()
    talk(actor="user-po-2")
    entries = consents()
    assert sorted(e.actor for e in entries) == [ACTOR, "user-po-2"]
    assert {e.action for e in entries} == {"voice.consent_granted"}
    assert all(e.details == {"notice_version": "v1", "channel": "push_to_talk"} for e in entries)


def test_consent_record_failure_keeps_the_gate_closed(monkeypatch):
    log = patch_inference(monkeypatch)

    def broken(event, *a, **k):
        raise RuntimeError("audit down")

    monkeypatch.setattr(audit, "record", broken)
    with pytest.raises(voice.ConsentNotRecorded):
        talk()
    assert log.transcribe_requests == []


@pytest.mark.parametrize("clip", [b"", b"RIFF-not-a-wav", pcm_to_wav(b"", 16000)])
def test_not_a_wav_is_refused_before_any_engine_call(monkeypatch, clip):
    log = patch_inference(monkeypatch)
    with pytest.raises(voice.UnsupportedAudio):
        talk(clip)
    assert log.transcribe_requests == [] and consents() == []


@pytest.mark.parametrize("rate", [24000, 48000])
def test_rate_the_engines_do_not_take_is_refused(monkeypatch, rate):
    log = patch_inference(monkeypatch)
    with pytest.raises(voice.UnsupportedAudio):
        talk(wav(rate=rate))
    assert log.transcribe_requests == []


def test_8khz_is_accepted(monkeypatch):
    patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    assert talk(wav(rate=8000)).audio_ms == 800


def test_utterance_length_boundary(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    assert talk(wav(ms=2000), max_utterance_s=2).audio_ms == 2000
    with pytest.raises(voice.UtteranceTooLong):
        talk(wav(ms=2020), max_utterance_s=2)
    assert len(log.transcribe_requests) == 1


def test_unlabelled_level_is_refused_by_an_external_engine(monkeypatch):
    patch_inference(monkeypatch, enforce_clearance="internal")
    with pytest.raises(inference.PolicyBlocked):
        voice.push_to_talk(wav(), actor=ACTOR, notice_version="v1",
                           settings=VoiceSettings(_env_file=None))  # VOICE_DATA_LEVEL unset: confidential


def test_engine_failure_propagates(monkeypatch):
    patch_inference(monkeypatch, transcribe_error=inference.NoModelAvailable("voice.transcribe"))
    with pytest.raises(inference.NoModelAvailable):
        talk()


def test_nothing_is_logged_of_the_words(monkeypatch, caplog):
    patch_inference(monkeypatch, text="MARKER-SECRET-WORDS")
    patch_detect(monkeypatch)
    caplog.set_level("DEBUG")
    assert talk().text == "MARKER-SECRET-WORDS"
    assert "MARKER-SECRET-WORDS" not in caplog.text


# ---- a second recognition language for the same clip: French said by the DG is mangled by the ar-TN model ----

def test_an_alternate_locale_is_sent_to_the_engine(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch, "fr")
    voice.push_to_talk(wav(), actor=ACTOR, notice_version="v1", locale="fr-FR", settings=settings())
    (request,) = log.transcribe_requests
    assert request.language == "fr-FR"


def test_the_main_locale_may_be_named(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    voice.push_to_talk(wav(), actor=ACTOR, notice_version="v1", locale="ar-TN", settings=settings())
    assert log.transcribe_requests[0].language == "ar-TN"


@pytest.mark.parametrize("locale", ["en-US", "fr-CA", "", "ar-TN; DROP"])
def test_any_other_locale_is_refused_before_the_engine(monkeypatch, locale):
    log = patch_inference(monkeypatch)
    with pytest.raises(voice.UnsupportedLocale):
        voice.push_to_talk(wav(), actor=ACTOR, notice_version="v1", locale=locale, settings=settings())
    assert log.transcribe_requests == []


def test_alternate_locales_follow_the_settings(monkeypatch):
    log = patch_inference(monkeypatch)
    patch_detect(monkeypatch)
    voice.push_to_talk(wav(), actor=ACTOR, notice_version="v1", locale="en-GB",
                       settings=settings(alternate_locales=("en-GB",)))
    assert log.transcribe_requests[0].language == "en-GB"
    with pytest.raises(voice.UnsupportedLocale):
        voice.push_to_talk(wav(), actor=ACTOR, notice_version="v1", locale="fr-FR",
                           settings=settings(alternate_locales=("en-GB",)))
