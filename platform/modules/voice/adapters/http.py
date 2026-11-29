"""voice HTTP adapter: push to talk from the console (#61). The clip is the request body (audio/wav); the consent
is the notice version the screen showed, in `X-Voice-Consent`. Who speaks comes from the session, never the body.
Neither the audio nor the transcript is logged or stored; error bodies carry neither."""
from fastapi import APIRouter, Header, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from modules.inference import contract as inference
from modules.voice import contract as voice

router = APIRouter(tags=["voice"])

# 30 s of 16 kHz mono 16-bit audio is 960 000 bytes; the WAV header and some slack on top
MAX_BODY_BYTES = 1_100_000
WAV_TYPES = frozenset({"audio/wav", "audio/x-wav", "audio/wave"})


@router.post("/voice/transcribe", response_model=voice.PushToTalkReply)
async def post_transcribe(request: Request,
                          x_voice_consent: str | None = Header(None)) -> voice.PushToTalkReply:
    """Transcribe one push-to-talk clip for the signed-in person. The text goes back to them only; the screen
    decides what it means (a command, or words for a text box they read before sending)."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Session requise.")
    content_type = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if content_type not in WAV_TYPES:
        raise HTTPException(415, "Format audio non accepté : WAV mono 16 bits attendu.")
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
        raise HTTPException(413, "Enregistrement trop long.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, "Enregistrement trop long.")
    try:
        return await run_in_threadpool(voice.push_to_talk, bytes(body), actor=user.id,
                                       notice_version=x_voice_consent)
    except voice.ConsentNotRecorded:
        raise HTTPException(428, "Consentement requis avant l'écoute.") from None
    except voice.UnsupportedAudio:
        raise HTTPException(415, "Format audio non accepté : WAV mono 16 bits à 8 ou 16 kHz attendu.") from None
    except voice.UtteranceTooLong:
        raise HTTPException(413, "Enregistrement trop long.") from None
    except inference.PolicyBlocked:
        raise HTTPException(503, "La voix n'est pas autorisée pour ce niveau de données.") from None
    except inference.InferenceError:
        raise HTTPException(503, "Service de reconnaissance vocale indisponible.") from None
