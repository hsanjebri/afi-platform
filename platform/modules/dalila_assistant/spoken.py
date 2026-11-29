"""dalila_assistant spoken turn: the consent first, the same turn on the transcript, then the checked reply text spoken.

The audio is synthesized from exactly the written reply's text (stripped), at level `public` in Dalila's voice, and
only when that text fits the voice cap. Synthesis that is unavailable (no voice for the language, a provider down)
leaves the written reply alone, with `spoken=False`. No audio and no transcript is kept or logged here.
"""
import base64
from collections.abc import Callable

from modules.dalila_assistant.models import AssistantReply, AssistantRequest, SpokenAskRequest, SpokenAssistantReply
from modules.voice import contract as voice

AskFunction = Callable[[AssistantRequest], AssistantReply]


class ConsentRequired(Exception):
    """The consent version sent is missing or is not the voice notice version in force."""


def ask_spoken(request: SpokenAskRequest, *, consent_version: str | None,
               ask: AskFunction | None = None) -> SpokenAssistantReply:
    """Check the consent, run `ask` on the transcript, then speak the reply text when it fits the voice cap."""
    settings = voice.get_voice_settings()
    if consent_version is None or consent_version != settings.consent_notice_version:
        raise ConsentRequired()
    if ask is None:
        from modules.dalila_assistant import contract
        ask = contract.ask
    reply = ask(AssistantRequest(device_id=request.device_id, conversation_id=request.conversation_id,
                                 text=request.transcript, language=request.language, channel=request.channel))
    spoken_text = reply.text.strip()
    if not spoken_text or len(spoken_text) > settings.max_reply_chars:
        return SpokenAssistantReply(reply=reply)
    try:
        synthesis = voice.synthesize(spoken_text, reply.language, level="public", product="dalila")
    except Exception:  # a speech failure never costs the written reply
        return SpokenAssistantReply(reply=reply)
    if synthesis is None:
        return SpokenAssistantReply(reply=reply)
    return SpokenAssistantReply(reply=reply, audio_b64=base64.b64encode(synthesis.audio).decode("ascii"),
                                audio_mime=synthesis.mime_type, spoken=True)
