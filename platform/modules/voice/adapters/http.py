"""voice HTTP adapter: push to talk from the console (#61) and from a Dalila visitor (#34). The clip is the request body (audio/wav); the consent
is the notice version the screen showed, in `X-Voice-Consent`. Who speaks comes from the session, never the body.
The Director General's ceilinged turn (#61) is `/voice/turns` (notice in `X-Voice-Notice`). Neither the audio nor the transcript is logged or stored; error bodies carry neither."""
import hashlib
import re
import threading
import time
from collections import deque

from datetime import UTC, datetime

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from modules.inference import contract as inference
from modules.voice import contract as voice

router = APIRouter(tags=["voice"])

# 30 s of 16 kHz mono 16-bit audio is 960 000 bytes; the WAV header and some slack on top
MAX_BODY_BYTES = 1_100_000
WAV_TYPES = frozenset({"audio/wav", "audio/x-wav", "audio/wave"})


async def _read_clip(request: Request) -> bytes:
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
    return bytes(body)


async def _turn(clip: bytes, actor: str, notice_version: str | None,
                locale: str | None = None) -> voice.PushToTalkReply:
    try:
        return await run_in_threadpool(voice.push_to_talk, clip, actor=actor, notice_version=notice_version,
                                       locale=locale)
    except voice.ConsentNotRecorded:
        raise HTTPException(428, "Consentement requis avant l'écoute.") from None
    except voice.UnsupportedLocale:
        raise HTTPException(422, "Langue de reconnaissance non acceptée.") from None
    except voice.UnsupportedAudio:
        raise HTTPException(415, "Format audio non accepté : WAV mono 16 bits à 8 ou 16 kHz attendu.") from None
    except voice.UtteranceTooLong:
        raise HTTPException(413, "Enregistrement trop long.") from None
    except inference.PolicyBlocked:
        raise HTTPException(503, "La voix n'est pas autorisée pour ce niveau de données.") from None
    except inference.InferenceError:
        raise HTTPException(503, "Service de reconnaissance vocale indisponible.") from None


@router.post("/voice/transcribe", response_model=voice.PushToTalkReply)
async def post_transcribe(request: Request,
                          x_voice_consent: str | None = Header(None),
                          x_voice_locale: str | None = Header(None)) -> voice.PushToTalkReply:
    """Transcribe one push-to-talk clip for the signed-in person. The text goes back to them only; the screen
    decides what it means (a command, or words for a text box they read before sending)."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Session requise.")
    return await _turn(await _read_clip(request), user.id, x_voice_consent, x_voice_locale)


# ---- a Dalila visitor (#34): no session, a device id; each device is limited in calls per minute ----

DEVICE_ID = re.compile(r"^[A-Za-z0-9_-]{16,64}$")  # DEVICE_ID_PATTERN of dalila_conversation
VISITOR_CALLS_PER_MINUTE = 12


class _PerDevice:
    """A sliding one-minute window per device, in this process. Not a defence against a determined client (the
    device id is chosen by the browser): it keeps one page from spending the speech quota in a loop."""

    def __init__(self, limit: int, window_s: float = 60.0, clock=time.monotonic):
        self.limit, self.window_s, self.clock = limit, window_s, clock
        self._calls: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self._lock:
            calls = self._calls.setdefault(key, deque())
            while calls and now - calls[0] >= self.window_s:
                calls.popleft()
            if len(calls) >= self.limit:
                return False
            calls.append(now)
            if len(self._calls) > 10_000:  # forget idle devices
                for idle in [k for k, v in self._calls.items() if not v]:
                    del self._calls[idle]
            return True


VISITOR_LIMIT = _PerDevice(VISITOR_CALLS_PER_MINUTE)


def visitor_actor(device_id: str) -> str:
    """The audit actor of a visitor: a hash of the device id, never the id itself."""
    return "visitor:" + hashlib.sha256(device_id.encode("utf-8")).hexdigest()[:16]


@router.post("/voice/visitor/transcribe", response_model=voice.PushToTalkReply)
async def post_visitor_transcribe(request: Request, x_device_id: str = Header(...),
                                  x_voice_consent: str | None = Header(None)) -> voice.PushToTalkReply:
    """Transcribe one clip for a Dalila visitor (public: no session). The screen shows the words before they are
    used, then sends them to the conversation."""
    if not DEVICE_ID.fullmatch(x_device_id):
        raise HTTPException(422, "Identifiant d'appareil invalide.")
    if not VISITOR_LIMIT.allow(x_device_id):
        raise HTTPException(429, "Trop de demandes vocales : réessayez dans une minute.")
    return await _turn(await _read_clip(request), visitor_actor(x_device_id), x_voice_consent)


# ---- the Director General's push-to-talk turn (#61): data level capped in the contract, nothing cached ----
NO_STORE = {"Cache-Control": "no-store"}


class VoiceTurnOut(BaseModel):
    outcome: str
    text: str | None = None
    language: str | None = None
    notice: str | None = None
    notice_text: str | None = None


def _refuse(status: int, detail: str) -> HTTPException:
    return HTTPException(status, detail, headers=NO_STORE)


async def _read_body(request: Request, limit: int) -> bytes:
    """The body, refused as soon as it is known to exceed `limit`: by Content-Length first, then while streaming."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise _refuse(413, "Enregistrement trop volumineux.")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise _refuse(413, "Enregistrement trop volumineux.")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/voice/turns", response_model=VoiceTurnOut)
async def voice_turn(request: Request, response: Response) -> VoiceTurnOut:
    """One push-to-talk turn: a transcript when heard, otherwise a refusal outcome with its plain notice."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise _refuse(401, "Session requise.")
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type not in WAV_TYPES:
        raise _refuse(415, "Format non pris en charge : audio/wav attendu.")
    data = await _read_body(request, voice.max_turn_bytes())
    response.headers["Cache-Control"] = "no-store"
    try:
        clip = voice.clip_from_wav(data)
    except ValueError:
        return VoiceTurnOut(outcome="unsupported_audio", notice="unsupported_audio",
                            notice_text=voice.notice_text("unsupported_audio", "fr"))
    result = await run_in_threadpool(
        voice.transcribe_turn, clip, actor=user.id, notice_version=request.headers.get("x-voice-notice", ""))
    return VoiceTurnOut(outcome=result.outcome, text=result.text, language=result.language, notice=result.notice,
                        notice_text=result.notice_text)


# ---- the hands-free session (#91): a short-lived token, the Director General only, no body ----

@router.post("/voice/session", response_model=voice.VoiceSessionToken)
async def voice_session(request: Request, response: Response) -> voice.VoiceSessionToken:
    """A 10-minute LiveKit token for the signed-in Director General. The request carries no body: nothing from the
    client (a level, a room, a role) is read. The roles come from the session, never from the request."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise _refuse(401, "Session requise.")
    response.headers["Cache-Control"] = "no-store"
    try:
        return voice.mint_session_token(actor_id=user.id, actor_roles=list(user.roles), now=datetime.now(UTC))
    except PermissionError:
        raise _refuse(403, "La voix mains libres est réservée à la direction générale.") from None
    except voice.VoiceError:
        raise _refuse(503, "La voix mains libres n'est pas configurée.") from None
