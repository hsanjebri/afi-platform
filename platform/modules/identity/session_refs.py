"""Keyed session references for analytics: the signed-in session and the anonymous Dalila visitor conversation."""
import hashlib
import hmac
import re

from modules.identity.contract import SessionRef, SessionRefKeyMissing
from modules.identity.settings import get_session_ref_settings

VISITOR_REF_DOMAIN = "dalila:"
_CONVERSATION_ID = re.compile(r"^[0-9a-f]{32}$")


def keyed_ref(message: str) -> SessionRef:
    """HMAC-SHA256 of `message` under SESSION_REF_KEY with the key fingerprint. Fails closed without a usable key."""
    key = get_session_ref_settings().key_bytes
    if key is None:
        raise SessionRefKeyMissing("SESSION_REF_KEY is missing or shorter than 32 characters")
    return SessionRef(
        ref=hmac.new(key, message.encode(), hashlib.sha256).hexdigest(),
        key_fp=hashlib.sha256(key).hexdigest()[:8],
    )


def visitor_session_ref(conversation_id: str) -> SessionRef:
    """The reference of one anonymous conversation: the domain prefix keeps it apart from signed-in references."""
    if not isinstance(conversation_id, str) or not _CONVERSATION_ID.fullmatch(conversation_id):
        raise ValueError("conversation_id must be 32 lowercase hexadecimal characters")
    return keyed_ref(VISITOR_REF_DOMAIN + conversation_id)
