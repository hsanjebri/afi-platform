"""voice engine: sessions, single-grant consent and one turn from audio to spoken reply (synchronous).

Nothing here keeps audio or text: a turn holds them in local variables only. Logs carry the opaque session
id, outcomes, a language code, durations and exception class names, never text, audio, the actor or a credential.
"""
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from kernel.data_levels import DataLevel, highest_level
from kernel.telemetry import get_logger
from modules.audit import contract as audit
from modules.inference import contract as inference
from modules.language import contract as language_module
from modules.language.contract import LanguageCode
from modules.voice import notices
from modules.voice.audio import SPEECH_RATES, duration_ms, pcm_to_wav, utterance_refusal, wav_to_pcm
from modules.voice.contract import (
    PushToTalkReply,
    UnsupportedAudio,
    UnsupportedLocale,
    UtteranceTooLong,
    AudioClip,
    Consent,
    ConsentNotRecorded,
    EndReason,
    NoticeCode,
    Phase,
    Publisher,
    ReplyMessage,
    Responder,
    ResponderInput,
    ResponderReply,
    SessionClosed,
    SessionConfig,
    SessionEnded,
    Synthesis,
    Transcript,
    TranscriptMessage,
    TurnCancelled,
    TurnOutcome,
    TurnResult,
)
from modules.voice.settings import VoiceSettings, get_voice_settings
from modules.voice.voices import Product, VoiceChoice, load_voices
from modules.voice.voices import voice_for as _voice_for

logger = get_logger("voice")

_POLL_S = 0.05


class VoiceSession:
    """In-memory session state. Holds no audio and no text."""

    __slots__ = (
        "config", "settings", "voices", "responder", "publisher",
        "_state", "_turn", "phase", "end_reason",
        "grant_appended", "grant_resolved", "revocation_written",
    )

    def __init__(self, config: SessionConfig, settings: VoiceSettings, voices: dict[str, VoiceChoice],
                 responder: Responder, publisher: Publisher):
        self.config = config
        self.settings = settings
        self.voices = voices
        self.responder = responder
        self.publisher = publisher
        self._state = threading.Lock()  # held only for field updates, never across I/O
        self._turn = threading.Lock()
        self.phase: Phase = "awaiting"
        self.end_reason: EndReason | None = None
        self.grant_appended = False
        self.grant_resolved = threading.Event()
        self.revocation_written = False


def open_session(config: SessionConfig, *, responder: Responder, publisher: Publisher,
                 settings: VoiceSettings | None = None) -> VoiceSession:
    settings = settings or get_voice_settings()
    return VoiceSession(config, settings, load_voices(settings.voices_file, config.product), responder, publisher)


def phase(session: VoiceSession) -> Phase:
    with session._state:
        return session.phase


def has_consent(session: VoiceSession) -> bool:
    return phase(session) == "granted"


def _end_locked(session: VoiceSession, reason: EndReason) -> None:
    if session.phase == "ended":
        return
    if session.phase == "awaiting":
        session.grant_resolved.set()  # no grant will ever be written
    session.phase = "ended"
    session.end_reason = reason


def end_session(session: VoiceSession, reason: EndReason) -> None:
    with session._state:
        _end_locked(session, reason)


def _consent_event(session: VoiceSession, action: str, at, details: dict[str, Any]) -> audit.AuditEvent:
    config = session.config
    suffix = "granted" if action == "voice.consent_granted" else "revoked"
    return audit.AuditEvent(
        dedupe_key=f"voice.consent:{config.session_id}:{suffix}", at=at, actor=config.actor,
        actor_kind=config.actor_kind, module="voice", action=action,
        target=f"voice_session:{config.session_id}", details=details)


def record_consent(session: VoiceSession, consent: Consent) -> None:
    with session._state:
        if session.phase == "ended":
            raise SessionEnded("the voice session is over")
        if session.phase != "awaiting":
            raise ConsentNotRecorded("one consent attempt per session")
        if consent.notice_version != session.settings.consent_notice_version:
            _end_locked(session, "consent_failed")
            raise ConsentNotRecorded("unknown notice version")
        session.phase = "recording"
        nonce = uuid.uuid4().hex
    try:
        event = _consent_event(session, "voice.consent_granted", consent.given_at, {
            "nonce": nonce, "notice_version": consent.notice_version, "level": session.config.level or "unset"})
        entry = audit.record(event)
        if entry.details.get("nonce") == nonce:  # another nonce means an existing entry: not ours
            session.grant_appended = True
    except Exception as error:
        logger.warning("session=%s consent record failed error=%s", session.config.session_id,
                       type(error).__name__)
    finally:
        session.grant_resolved.set()
    with session._state:
        if session.grant_appended and session.phase == "recording":
            session.phase = "granted"
            return
        _end_locked(session, "consent_failed")  # no-op when already ended: a completion never leaves "ended"
    raise ConsentNotRecorded("the consent record was not written")


def record_revocation(session: VoiceSession) -> bool:
    # background threads only: the gate never waits on this, and neither does the wait last forever
    if not session.grant_resolved.wait(session.settings.consent_timeout_s):
        logger.warning("session=%s revocation skipped reason=grant_unresolved", session.config.session_id)
        return False
    with session._state:
        if not session.grant_appended or session.revocation_written:
            return False
        reason = session.end_reason
    try:
        nonce = uuid.uuid4().hex
        entry = audit.record(_consent_event(session, "voice.consent_revoked", _now(), {
            "nonce": nonce, "reason": reason or "revoked"}))
        if entry.details.get("nonce") != nonce:
            return False
        with session._state:
            session.revocation_written = True
        return True
    except Exception as error:
        logger.warning("session=%s revocation record failed error=%s", session.config.session_id,
                       type(error).__name__)
        return False


def revoke_consent(session: VoiceSession) -> bool:
    end_session(session, "revoked")
    return record_revocation(session)


def _now() -> datetime:
    return datetime.now(UTC)


def voice_for(language: LanguageCode | None, settings: VoiceSettings | None = None, *,
              product: Product | None = None) -> VoiceChoice | None:
    settings = settings or get_voice_settings()
    return _voice_for(language, load_voices(settings.voices_file, product))


def notice_text(code: NoticeCode, language: str | None) -> str:
    return notices.notice_text(code, notices.notice_language(language, None))  # type: ignore[arg-type]


def placeholder_responder(request: ResponderInput) -> ResponderReply:
    if notices.notice_language(request.language, None) == "ar":
        text = "تم استلام طلبك ؛ هذا جواب تجريبي ثابت."
    else:
        text = "Votre demande a été reçue ; ceci est une réponse d'essai fixe."
    return ResponderReply(text=text, level="public")


def transcribe(clip: AudioClip, *, level: DataLevel | None = None, locale: str | None = None,
               settings: VoiceSettings | None = None) -> Transcript:
    settings = settings or get_voice_settings()
    request = inference.TranscribeRequest(
        task=settings.stt_task, audio=pcm_to_wav(clip.pcm, clip.sample_rate), mime_type="audio/wav",
        language=locale or settings.recognition_locale, level=level)
    result = inference.transcribe(request)
    text = result.text
    detected = None
    if text.strip():
        try:
            detected = language_module.detect(text, level=level).language
        except Exception as error:  # an unknown language only costs the spoken reply
            logger.warning("language detection failed error=%s", type(error).__name__)
    return Transcript(text=text, language=detected, audio_ms=clip.duration_ms)


def synthesize(text: str, language: LanguageCode | None, *, level: DataLevel | None = None,
               settings: VoiceSettings | None = None, product: Product | None = None) -> Synthesis | None:
    settings = settings or get_voice_settings()
    voice = voice_for(language, settings, product=product)
    if voice is None:
        return None
    return _speak(settings, text, voice, level)


def _speak(settings: VoiceSettings, text: str, voice: VoiceChoice, level: DataLevel | None) -> Synthesis:
    speech = inference.speak(inference.SpeakRequest(
        task=settings.tts_task, text=text, language=voice.locale, voice=voice.voice,
        provider_voices=dict(voice.provider_voices), level=level))
    return Synthesis(audio=speech.audio, mime_type=speech.mime_type, voice_locale=voice.locale)


class _Timings:
    __slots__ = ("stt", "responder", "tts")

    def __init__(self) -> None:
        self.stt = self.responder = self.tts = 0


def _ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def _send_notice(session: VoiceSession, code: NoticeCode, language: LanguageCode | None,
                 still_open: Callable[[], bool]) -> None:
    """A notice goes out only while still_open(); a failed send is swallowed and only its class name is logged."""
    try:
        if not still_open():
            return
        text = notices.notice_text(code, notices.notice_language(language, session.config.recognition_locale))
        session.publisher.publish_reply(
            ReplyMessage(session_id=session.config.session_id, text=text, language=language, spoken=False,
                         notice=code, notice_text=text),
            still_open=still_open)
    except Exception as error:
        logger.warning("session=%s notice send failed error=%s", session.config.session_id, type(error).__name__)


class _Stop(Exception):
    """Internal: the turn ends with this outcome."""

    def __init__(self, outcome: TurnOutcome, language: LanguageCode | None = None):
        self.outcome = outcome
        self.language = language


def _delivery(session: VoiceSession, language: LanguageCode | None, send: Callable[[], None]) -> None:
    """Run one delivery; map the publisher's failures to a turn outcome."""
    try:
        send()
    except TurnCancelled:
        raise _Stop("cancelled", language) from None
    except SessionClosed:
        end_session(session, "send_unconfirmed")
        raise _Stop("session_closed", language) from None
    except Exception:
        raise _Stop("publish_failed", language) from None


def _run_responder(session: VoiceSession, request: ResponderInput) -> tuple[str, ResponderReply | None]:
    done = threading.Event()
    box: list[Any] = []

    def work() -> None:
        try:
            box.append(session.responder(request))
        except BaseException as error:  # the class name only: the message may hold text
            box.append(type(error))
        finally:
            done.set()

    threading.Thread(target=work, name="voice-responder", daemon=True).start()
    deadline = time.monotonic() + session.settings.responder_timeout_s
    while not done.is_set():
        if phase(session) == "ended":
            return "ended", None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "timeout", None
        done.wait(min(_POLL_S, remaining))
    reply = box[0]
    if isinstance(reply, ResponderReply) and reply.text.strip():
        return "done", reply
    return "failed", None


def handle_utterance(session: VoiceSession, clip: AudioClip) -> TurnResult:
    if not session._turn.acquire(blocking=False):
        return TurnResult(outcome="busy")
    timings = _Timings()
    language: LanguageCode | None = None
    spoken = False
    try:
        try:
            language, spoken = _turn(session, clip, timings)
            outcome: TurnOutcome = "spoken" if spoken else "text_only"
        except _Stop as stop:
            outcome = stop.outcome
            language = stop.language
    finally:
        session._turn.release()
    audio_ms = clip.duration_ms
    logger.info("session=%s outcome=%s language=%s audio_ms=%d stt_ms=%d responder_ms=%d tts_ms=%d",
                session.config.session_id, outcome, language or "none", audio_ms, timings.stt,
                timings.responder, timings.tts)
    return TurnResult(outcome=outcome, language=language, spoken=spoken,
                      timings_ms={"stt": timings.stt, "responder": timings.responder, "tts": timings.tts})


def _turn(session: VoiceSession, clip: AudioClip, timings: _Timings) -> tuple[LanguageCode | None, bool]:
    settings = session.settings
    config = session.config
    with session._state:
        current = session.phase
    if current == "ended":
        raise _Stop("session_closed")
    if current != "granted":
        _send_notice(session, "consent_required", None, lambda: phase(session) != "ended")
        raise _Stop("consent_required")

    def still_open() -> bool:
        return phase(session) == "granted"

    def refuse(code: NoticeCode | None, outcome: TurnOutcome, language: LanguageCode | None = None) -> _Stop:
        if code is not None:
            _send_notice(session, code, language, still_open)
        return _Stop(outcome, language)

    refusal = utterance_refusal(clip.pcm, clip.sample_rate, settings.max_utterance_s)
    if refusal == "empty_audio":
        raise refuse(None, "empty_audio")
    if refusal == "too_long":
        raise refuse("too_long", "too_long")
    if refusal == "unsupported_audio":
        raise refuse("unsupported_audio", "unsupported_audio")

    began = time.monotonic()
    try:
        transcript = transcribe(clip, level=config.level, locale=config.recognition_locale, settings=settings)
    except inference.PolicyBlocked:
        timings.stt = _ms(began)
        raise refuse("voice_not_allowed", "voice_not_allowed") from None
    except Exception:
        timings.stt = _ms(began)
        raise refuse("stt_unavailable", "stt_unavailable") from None
    timings.stt = _ms(began)
    language = transcript.language
    if not transcript.text.strip():
        raise refuse("nothing_heard", "nothing_heard", language)

    if not still_open():
        raise refuse(None, "cancelled", language)
    _delivery(session, language, lambda: session.publisher.publish_transcript(
        TranscriptMessage(session_id=config.session_id, text=transcript.text, language=language),
        still_open=still_open))

    if not still_open():
        raise refuse(None, "cancelled", language)
    began = time.monotonic()
    status, reply = _run_responder(session, ResponderInput(
        text=transcript.text, language=language, session_id=config.session_id, level=config.level))
    timings.responder = _ms(began)
    if status == "ended":
        raise refuse(None, "cancelled", language)
    if status == "timeout":
        raise refuse("responder_timeout", "responder_timeout", language)
    if status == "failed" or reply is None:
        raise refuse("responder_failed", "responder_failed", language)
    if not still_open():
        raise refuse(None, "cancelled", language)

    notice: NoticeCode | None = None
    audio: Synthesis | None = None
    voice = _voice_for(language, session.voices)
    if voice is None:
        notice = "no_voice_for_language"
    elif len(reply.text) > settings.max_reply_chars:
        notice = "too_long_to_speak"
    elif config.speech_level_from_reply and reply.level not in ("public", "internal"):
        notice = "not_spoken"  # hands-free (#91): the code that wrote the reply decided it is not to be read aloud
    else:
        began = time.monotonic()
        # hands-free: the session level covers the audio that came in; the speech models only ever see the reply,
        # at the level the code granted it after the guards scan. Otherwise the highest of the two.
        speak_level = reply.level if config.speech_level_from_reply else highest_level([config.level, reply.level])
        try:
            audio = _speak(settings, reply.text, voice, speak_level)
        except Exception:
            notice = "speech_unavailable"
        timings.tts = _ms(began)
    if not still_open():
        raise refuse(None, "cancelled", language)

    notice_body = None
    if notice is not None:
        notice_body = notices.notice_text(notice, notices.notice_language(language, config.recognition_locale))
    message = ReplyMessage(session_id=config.session_id, text=reply.text, language=language,
                           spoken=audio is not None, notice=notice, notice_text=notice_body)
    _delivery(session, language, lambda: session.publisher.publish_reply(message, still_open=still_open))
    if audio is not None:
        _delivery(session, language, lambda: session.publisher.play(audio.audio, audio.mime_type, still_open=still_open))
    return language, audio is not None


# ---- push to talk (#61): one clip over HTTP, consent first ----

PUSH_TO_TALK_TARGET = "voice_push_to_talk"


def _push_to_talk_consent(actor: str, notice_version: str, at: datetime) -> None:
    """Write (or find) today's consent entry for this person; any failure keeps the gate closed."""
    day = at.strftime("%Y-%m-%d")
    event = audit.AuditEvent(
        dedupe_key=f"voice.consent:push_to_talk:{actor}:{day}", at=at, actor=actor, actor_kind="user",
        module="voice", action="voice.consent_granted", target=PUSH_TO_TALK_TARGET,
        details={"notice_version": notice_version, "channel": "push_to_talk"})
    try:
        audit.record(event)
    except Exception as error:
        logger.warning("push-to-talk consent not recorded error=%s", type(error).__name__)
        raise ConsentNotRecorded("consent record not written") from None


def push_to_talk(wav: bytes, *, actor: str, notice_version: str | None, locale: str | None = None,
                 settings: VoiceSettings | None = None) -> PushToTalkReply:
    settings = settings or get_voice_settings()
    if not actor or notice_version != settings.consent_notice_version:
        raise ConsentNotRecorded("consent required")
    if locale is not None and locale != settings.recognition_locale and locale not in settings.alternate_locales:
        raise UnsupportedLocale("recognition language not accepted")
    try:
        pcm, rate = wav_to_pcm(wav)
    except ValueError:
        raise UnsupportedAudio("not a mono 16-bit wav") from None
    if rate not in SPEECH_RATES or not pcm:
        raise UnsupportedAudio("sample rate not accepted")
    ms = duration_ms(pcm, rate)
    if ms > settings.max_utterance_s * 1000:
        raise UtteranceTooLong("clip too long")
    _push_to_talk_consent(actor, notice_version, _now())
    transcript = transcribe(AudioClip(pcm=pcm, sample_rate=rate), level=settings.data_level,
                            locale=locale or settings.recognition_locale, settings=settings)
    logger.info("push_to_talk audio_ms=%d locale=%s language=%s heard=%s", ms, locale or settings.recognition_locale,
                transcript.language, bool(transcript.text.strip()))
    return PushToTalkReply(text=transcript.text.strip(), language=transcript.language, audio_ms=ms)
