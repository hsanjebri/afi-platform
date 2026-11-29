"""RFC 4226 / RFC 6238 one-time codes, standard library only."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
from datetime import datetime
from urllib.parse import quote

_DIGIT_MAP = {
    **{0x0660 + i: ord("0") + i for i in range(10)},  # Arabic-Indic
    **{0x06F0 + i: ord("0") + i for i in range(10)},  # Eastern Arabic-Indic
}
_CODE = re.compile(r"[0-9]{6}")


def new_secret() -> bytes:
    return secrets.token_bytes(20)


def to_base32(secret: bytes) -> str:
    return base64.b32encode(secret).decode("ascii").rstrip("=").upper()


def from_base32(text: str) -> bytes:
    cleaned = text.replace(" ", "").upper()
    return base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))


def hotp(secret: bytes, counter: int, digits: int = 6) -> str:
    mac = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**digits).zfill(digits)


def step_of(at: datetime, period: int = 30) -> int:
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return int(at.timestamp() // period)


def normalise(code: str) -> str | None:
    text = code.replace(" ", "").translate(_DIGIT_MAP)
    return text if _CODE.fullmatch(text) else None


def match(
    secret: bytes,
    code: str,
    at: datetime,
    *,
    after_step: int | None,
    drift: int = 1,
    period: int = 30,
) -> int | None:
    """Step of the code if valid within the drift window and newer than after_step."""
    clean = normalise(code)
    candidate = (clean or "000000").encode("ascii")
    current = step_of(at, period)
    found: int | None = None
    for step in range(current - drift, current + drift + 1):
        same = hmac.compare_digest(hotp(secret, step).encode("ascii"), candidate)
        if same and clean is not None and (after_step is None or step > after_step):
            found = step
    return found


def provisioning_uri(secret: bytes, account: str, issuer: str) -> str:
    label = f"{quote(issuer, safe='')}:{quote(account, safe='')}"
    return (
        f"otpauth://totp/{label}?secret={to_base32(secret)}"
        f"&issuer={quote(issuer, safe='')}&algorithm=SHA1&digits=6&period=30"
    )
