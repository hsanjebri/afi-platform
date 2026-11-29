"""dalila_widget spoken turn: the checks that follow the site key, then speech to text, then the port's spoken answer.

The widget script sends one WAV clip with the voice notice version it showed and a device id. The order is a rule:
the notice version (428), the content type (415), the size (413), the device id (422); then the consent is recorded
and the clip is transcribed by the voice module before any conversation port sees a word. A refusal carries a fixed
reason code, never audio, text, a device id or a key.
"""
import hashlib
import re
from dataclasses import dataclass

from pydantic import TypeAdapter

from modules.dalila_widget import contract
from modules.dalila_widget.models import ConversationId, Language, PageContext, SpokenConversationRequest
from modules.voice import contract as voice

DEVICE_ID_PATTERN = r"^[A-Za-z0-9_-]{16,64}$"
_DEVICE_ID = re.compile(DEVICE_ID_PATTERN)
_LANGUAGES = ("fr", "ar", "en")
WAV_TYPE = "audio/wav"


@dataclass(frozen=True)
class Refusal:
    status: int
    reason: str


def check_headers(*, consent: str | None, content_type: str | None) -> Refusal | None:
    """The refusals that need no body: the voice notice version, then the content type."""
    if consent is None or consent != voice.get_voice_settings().consent_notice_version:
        return Refusal(428, "consent_required")
    if (content_type or "").split(";")[0].strip().lower() != WAV_TYPE:
        return Refusal(415, "unsupported_media_type")
    return None


def parse_query(lang: str | None, conversation_id: str | None) -> tuple[Language | None, ConversationId | None]:
    """The query parameters, checked. Raises pydantic's ValidationError."""
    language = PageContext(language=lang).language if lang is not None else None
    return language, TypeAdapter(ConversationId | None).validate_python(conversation_id)


def max_body_bytes() -> int:
    return voice.max_turn_bytes()


def check_device(device_id: str | None) -> Refusal | None:
    if device_id is None or not _DEVICE_ID.fullmatch(device_id):
        return Refusal(422, "invalid_device")
    return None


def actor_for(device_id: str) -> str:
    return "widget:" + hashlib.sha256(device_id.encode()).hexdigest()[:16]


def spoken_turn(wav: bytes, *, device_id: str, consent: str, language: Language | None,
                conversation_id: ConversationId | None) -> Refusal | dict:
    """Transcribe the clip, then ask the installed port. The reply body, or the refusal to send."""
    try:
        clip = voice.clip_from_wav(wav)
    except ValueError:
        return Refusal(422, "unsupported_audio")
    result = voice.transcribe_turn(clip, actor=actor_for(device_id), notice_version=consent)
    if result.outcome != "heard" or not result.text:
        return Refusal(422, result.outcome if result.outcome != "heard" else "nothing_heard")
    lang = language or (result.language if result.language in _LANGUAGES else "fr")
    answer = contract.ask_spoken(SpokenConversationRequest(
        transcript=result.text, context=PageContext(language=lang), conversation_id=conversation_id,
        consent_version=consent))
    if answer is None:
        return Refusal(503, "spoken_unavailable")
    return {"heard": result.text, "answer": answer.answer.model_dump(mode="json"),
            "audio_b64": answer.audio_b64, "audio_mime": answer.audio_mime}
