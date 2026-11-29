"""AES-256-GCM box for secrets at rest, bound to an owner through associated data."""

from __future__ import annotations

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_PREFIX = "v1."
_NONCE = 12


class SecretUnreadable(ValueError):
    def __init__(self) -> None:
        super().__init__("secret unreadable")


def parse_key(value: str) -> bytes | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError):
        return None
    return raw if len(raw) == 32 else None


def encrypt(key: bytes, plaintext: bytes, *, aad: bytes) -> str:
    nonce = os.urandom(_NONCE)
    sealed = AESGCM(key).encrypt(nonce, plaintext, aad)
    return _PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode("ascii")


def decrypt(key: bytes, token: str, *, aad: bytes) -> bytes:
    try:
        if not token.startswith(_PREFIX):
            raise SecretUnreadable
        raw = base64.urlsafe_b64decode(token[len(_PREFIX) :].encode("ascii"))
        if len(raw) <= _NONCE:
            raise SecretUnreadable
        return AESGCM(key).decrypt(raw[:_NONCE], raw[_NONCE:], aad)
    except SecretUnreadable:
        raise SecretUnreadable from None
    except (InvalidTag, binascii.Error, ValueError, UnicodeError, TypeError):
        raise SecretUnreadable from None
