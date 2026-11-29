"""#91 U6: the session token. Decoded here with the standard library, the way LiveKit's server would."""
import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import pytest

from modules.voice import contract as voice
from modules.voice import token as token_module
from modules.voice.settings import VoiceSettings

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)
SECRET = "test-secret-" + "x" * 24
KEY = "APItestkey"


def settings(**over) -> VoiceSettings:
    base = {"livekit_url": "wss://livekit.example.test", "livekit_api_key": KEY, "livekit_api_secret": SECRET}
    return VoiceSettings(_env_file=None, **{**base, **over})


def mint(roles=("director_general",), actor="user-42", now=NOW, **over):
    return voice.mint_session_token(actor_id=actor, actor_roles=roles, now=now, settings=settings(**over))


def decode(token: str, secret: str = SECRET) -> dict:
    head, body, sig = token.split(".")
    expected = base64.urlsafe_b64encode(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    assert hmac.compare_digest(expected.rstrip(b"="), sig.encode()), "bad signature"
    assert json.loads(base64.urlsafe_b64decode(head + "==")) == {"alg": "HS256", "typ": "JWT"}
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def test_claims_and_grants():
    minted = mint()
    claims = decode(minted.token)
    assert (claims["iss"], claims["sub"]) == (KEY, "user-42")
    grant = claims["video"]
    assert grant["room"] == minted.room and grant["roomJoin"] is True
    assert grant["canPublish"] is True and grant["canPublishSources"] == ["microphone"]
    assert grant["canSubscribe"] is True and grant["canUpdateOwnMetadata"] is False
    for forbidden in ("roomAdmin", "roomCreate", "roomList", "roomRecord", "ingressAdmin", "hidden", "recorder",
                      "agent", "canSubscribeMetrics"):
        assert forbidden not in grant, forbidden
    assert claims["attributes"] == {"roles": "director_general"}


def test_room_is_under_the_prefix_and_per_person():
    a, b = mint(actor="user-a"), mint(actor="user-b")
    assert a.room.startswith("rassed-dg-") and len(a.room) > len("rassed-dg-")
    assert a.room != b.room and a.room == mint(actor="user-a").room
    assert "user-a" not in a.room  # opaque
    assert a.url == "wss://livekit.example.test"


@pytest.mark.parametrize("offset,valid", [(599, True), (600, False), (601, False)])
def test_ttl_boundaries(offset, valid):
    minted = mint()
    assert voice.mint_session_token and token_module.SESSION_TOKEN_TTL_S == 600
    assert minted.expires_at == NOW + timedelta(seconds=600)
    claims = decode(minted.token)
    assert claims["exp"] - claims["nbf"] == 600 and claims["exp"] == int(minted.expires_at.timestamp())
    assert token_module.token_valid_at(minted, NOW + timedelta(seconds=offset)) is valid


def test_ttl_follows_now():
    later = NOW + timedelta(hours=3)
    assert mint(now=later).expires_at == later + timedelta(seconds=600)


@pytest.mark.parametrize("roles", [(), ("procurement_officer",), ("committee_secretariat", "super_admin"),
                                   ("Director_General",)])
def test_only_the_director_general_gets_a_token(roles):
    with pytest.raises(PermissionError):
        mint(roles=roles)


def test_blank_actor_is_refused():
    with pytest.raises(PermissionError):
        mint(actor="  ")


def test_naive_now_is_refused():
    with pytest.raises(ValueError):
        mint(now=datetime(2026, 11, 29, 9, 0))


@pytest.mark.parametrize("missing,over", [
    ("LIVEKIT_API_SECRET", {"livekit_api_secret": None}),
    ("LIVEKIT_API_KEY", {"livekit_api_key": None}),
    ("LIVEKIT_URL", {"livekit_url": None}),
])
def test_missing_configuration_is_a_clear_error_naming_no_value(missing, over):
    with pytest.raises(token_module.SessionTokenUnavailable) as info:
        mint(**over)
    assert missing in str(info.value)
    assert SECRET not in str(info.value) and KEY not in str(info.value)
    assert isinstance(info.value, voice.VoiceError)


def test_the_secret_is_not_in_the_token_or_its_repr():
    minted = mint()
    assert SECRET not in minted.token and SECRET not in repr(minted) and minted.token not in repr(minted)
    assert KEY in json.dumps(decode(minted.token))  # the key id is public, it is the issuer
