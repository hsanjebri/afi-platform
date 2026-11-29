import base64
import os

import pytest

from modules.identity import secretbox

KEY = os.urandom(32)
AAD = b"identity.totp:user-1"


def test_round_trip_and_tamper():
    token = secretbox.encrypt(KEY, b"secret-bytes", aad=AAD)
    assert token.startswith("v1.")
    assert secretbox.decrypt(KEY, token, aad=AAD) == b"secret-bytes"
    raw = bytearray(base64.urlsafe_b64decode(token[3:]))
    raw[-1] ^= 1
    tampered = "v1." + base64.urlsafe_b64encode(bytes(raw)).decode()
    with pytest.raises(secretbox.SecretUnreadable) as err:
        secretbox.decrypt(KEY, tampered, aad=AAD)
    assert "secret-bytes" not in str(err.value)
    for bad in ("v2.abcd", "v1.%%%", "v1.", "garbage", ""):
        with pytest.raises(secretbox.SecretUnreadable):
            secretbox.decrypt(KEY, bad, aad=AAD)


def test_other_user_cannot_decrypt():
    token = secretbox.encrypt(KEY, b"x", aad=AAD)
    with pytest.raises(secretbox.SecretUnreadable):
        secretbox.decrypt(KEY, token, aad=b"identity.totp:user-2")


def test_wrong_key():
    token = secretbox.encrypt(KEY, b"x", aad=AAD)
    with pytest.raises(secretbox.SecretUnreadable):
        secretbox.decrypt(os.urandom(32), token, aad=AAD)


def test_parse_key():
    def enc(n):
        return base64.urlsafe_b64encode(os.urandom(n)).decode()

    assert secretbox.parse_key(enc(32)) is not None and len(secretbox.parse_key(enc(32))) == 32
    assert secretbox.parse_key(enc(32).rstrip("=")) is not None
    assert secretbox.parse_key(enc(31)) is None
    assert secretbox.parse_key(enc(33)) is None
    assert secretbox.parse_key("not base64 !!") is None
    assert secretbox.parse_key("") is None


def test_nonce_differs():
    assert secretbox.encrypt(KEY, b"x", aad=AAD) != secretbox.encrypt(KEY, b"x", aad=AAD)
