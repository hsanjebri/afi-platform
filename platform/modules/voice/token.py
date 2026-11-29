"""voice session token (#91): a short-lived LiveKit access token for the Director General's hands-free session.

The token is a standard LiveKit JWT (HS256, built here with the standard library so nothing needs the SDK to mint one).
It lets its holder join one room named `rassed-dg-<id>`, publish the microphone and send small data messages (the
consent and the interrupt button), and subscribe to what the worker says. It grants no camera, no screen, no admin
right, no recording and no change of its own metadata. The roles ride in `attributes`, which only the signed token can
set: the worker admits a participant on that role. The key and the secret are read from `VoiceSettings`, never from the
repository, and never appear in a message or a log line.
"""
import base64
import hashlib
import hmac
import json
from collections.abc import Sequence
from datetime import datetime, timedelta

from modules.voice import contract as voice
from modules.voice.settings import VoiceSettings, get_voice_settings

SESSION_TOKEN_TTL_S = 600
ROOM_PREFIX = "rassed-dg-"
DIRECTOR_GENERAL = "director_general"


class SessionTokenUnavailable(voice.VoiceError):
    """The LiveKit URL, key or secret is not configured. The message names variables, never values."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _json(value: dict) -> bytes:
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")


def room_for(actor_id: str) -> str:
    """The room of one person: stable, opaque, and under the prefix the worker accepts."""
    return ROOM_PREFIX + hashlib.sha256(actor_id.encode("utf-8")).hexdigest()[:16]


def mint_session_token(*, actor_id: str, actor_roles: Sequence[str], now: datetime,
                       settings: VoiceSettings | None = None) -> voice.VoiceSessionToken:
    """Raises PermissionError for anyone but the Director General, SessionTokenUnavailable when LiveKit is not set up."""
    if DIRECTOR_GENERAL not in actor_roles:
        raise PermissionError("the hands-free voice session is for the Director General")
    if not actor_id.strip():
        raise PermissionError("no actor")
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    settings = settings or get_voice_settings()
    missing = [name for name, value in (
        ("LIVEKIT_URL", settings.livekit_url),
        ("LIVEKIT_API_KEY", settings.livekit_api_key and settings.livekit_api_key.get_secret_value()),
        ("LIVEKIT_API_SECRET", settings.livekit_api_secret and settings.livekit_api_secret.get_secret_value()))
        if not value]
    if missing:
        raise SessionTokenUnavailable("hands-free voice is not configured: " + ", ".join(missing))
    assert settings.livekit_api_key is not None and settings.livekit_api_secret is not None and settings.livekit_url
    expires_at = now + timedelta(seconds=SESSION_TOKEN_TTL_S)
    room = room_for(actor_id)
    claims = {
        "iss": settings.livekit_api_key.get_secret_value(),
        "sub": actor_id,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "attributes": {"roles": DIRECTOR_GENERAL},
        "video": {
            "room": room, "roomJoin": True,
            "canPublish": True, "canPublishSources": ["microphone"],  # the microphone only: no camera, no screen
            "canSubscribe": True,
            "canPublishData": True,  # the consent and the interrupt button travel as data messages
            "canUpdateOwnMetadata": False,
        },
    }
    signing_input = _b64(_json({"alg": "HS256", "typ": "JWT"})) + "." + _b64(_json(claims))
    signature = hmac.new(settings.livekit_api_secret.get_secret_value().encode("utf-8"),
                         signing_input.encode("ascii"), hashlib.sha256).digest()
    return voice.VoiceSessionToken(token=signing_input + "." + _b64(signature), url=settings.livekit_url,
                                   room=room, expires_at=expires_at)


def token_valid_at(token: voice.VoiceSessionToken, at: datetime) -> bool:
    """True strictly before `expires_at`: the token stops working at the second it expires."""
    return at < token.expires_at
