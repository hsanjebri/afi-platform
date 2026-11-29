"""voice push-to-talk: one stateless HTTP turn, from a WAV to a transcript (#61).

The order is a rule: the notice version, the consent record, the level, the audio, then speech to text. A refusal
is a result, never an exception. Nothing is kept: the clip and the text live in local variables, and logs carry the
outcome, a language code and durations, never text, audio or the actor.
"""
import math
import time
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from kernel.data_levels import DATA_LEVELS, effective_level
from kernel.telemetry import get_logger
from modules.audit import contract as audit
from modules.inference import contract as inference
from modules.voice import notices, service
from modules.voice.audio import utterance_refusal, wav_to_pcm
from modules.voice.contract import PUSH_TO_TALK_CEILING, AudioClip, NoticeCode, PushToTalkResult
from modules.voice.settings import VoiceSettings, get_voice_settings

logger = get_logger("voice")

TUNIS = ZoneInfo("Africa/Tunis")
TARGET_RATE = 16000  # the rate the screen sends
WAV_HEADER_BYTES = 44
_SAMPLE_BYTES = 2

# the refusals that carry a plain notice; empty audio is silence, so it has none
_NOTICES: dict[str, NoticeCode] = {
    "consent_required": "consent_required", "too_long": "too_long", "unsupported_audio": "unsupported_audio",
    "voice_not_allowed": "voice_not_allowed", "stt_unavailable": "stt_unavailable",
    "nothing_heard": "nothing_heard",
}


def clip_from_wav(data: bytes) -> AudioClip:
    pcm, rate = wav_to_pcm(data)
    return AudioClip(pcm=pcm, sample_rate=rate)  # type: ignore[arg-type]  # wav_to_pcm only returns known rates


def max_turn_bytes(settings: VoiceSettings | None = None) -> int:
    settings = settings or get_voice_settings()
    # rounded to 6 places first so that a float product like 19199.999999999996 is not floored one sample short
    samples = math.floor(round(TARGET_RATE * settings.max_utterance_s, 6))
    return WAV_HEADER_BYTES + _SAMPLE_BYTES * samples


def _refusal(outcome: str, language=None) -> PushToTalkResult:
    notice = _NOTICES.get(outcome)
    text = notices.notice_text(notice, notices.notice_language(language, None)) if notice else None
    return PushToTalkResult(outcome=outcome, language=language, notice=notice, notice_text=text)  # type: ignore[arg-type]


def _record_consent(actor: str, notice_version: str, settings: VoiceSettings, now: datetime) -> bool:
    """One `voice.consent_granted` entry per actor, notice version and Tunis day. False when it cannot be written."""
    day = now.astimezone(TUNIS).date().isoformat()
    try:
        audit.record(audit.AuditEvent(
            dedupe_key=f"voice.ptt_consent:{actor}:{notice_version}:{day}", at=now, actor=actor,
            actor_kind="user", module="voice", action="voice.consent_granted", target=f"voice_actor:{actor}",
            details={"notice_version": notice_version, "level": settings.data_level or "unset",
                     "channel": "push_to_talk"}))
    except Exception as error:  # fail closed; the class name only: the message may carry the key, which holds the actor
        logger.warning("push_to_talk consent record failed error=%s", type(error).__name__)
        return False
    return True


def _decide(clip: AudioClip, actor: str, notice_version: str, settings: VoiceSettings,
            now: datetime) -> PushToTalkResult:
    if notice_version != settings.consent_notice_version:
        return _refusal("consent_required")
    if not _record_consent(actor, notice_version, settings, now):
        return _refusal("consent_required")

    level = settings.data_level  # never a parameter: the request cannot raise it
    if DATA_LEVELS.index(effective_level(level)) > DATA_LEVELS.index(PUSH_TO_TALK_CEILING):
        return _refusal("voice_not_allowed")

    refusal = utterance_refusal(clip.pcm, clip.sample_rate, settings.max_utterance_s)
    if refusal is not None:
        return _refusal(refusal)

    try:
        transcript = service.transcribe(clip, level=level, locale=None, settings=settings)
    except inference.PolicyBlocked:
        return _refusal("voice_not_allowed")
    except Exception as error:
        logger.warning("push_to_talk stt failed error=%s", type(error).__name__)
        return _refusal("stt_unavailable")
    if not transcript.text.strip():
        return _refusal("nothing_heard", transcript.language)
    return PushToTalkResult(outcome="heard", text=transcript.text, language=transcript.language)


def transcribe_turn(clip: AudioClip, *, actor: str, notice_version: str, settings: VoiceSettings | None = None,
                    now: Callable[[], datetime] | None = None) -> PushToTalkResult:
    settings = settings or get_voice_settings()
    began = time.monotonic()
    result = _decide(clip, actor, notice_version, settings, (now or (lambda: datetime.now(UTC)))())
    logger.info("push_to_talk outcome=%s language=%s audio_ms=%d total_ms=%d", result.outcome,
                result.language or "none", clip.duration_ms, int((time.monotonic() - began) * 1000))
    return result
