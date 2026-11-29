from datetime import UTC, datetime
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from modules.identity import totp

RFC_SECRET = b"12345678901234567890"


def at(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


def test_rfc4226_vectors():
    expected = "755224 287082 359152 969429 338314 254676 287922 162583 399871 520489".split()
    assert [totp.hotp(RFC_SECRET, n) for n in range(10)] == expected


@pytest.mark.parametrize(
    ("seconds", "code"),
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_rfc6238_vectors(seconds, code):
    assert totp.hotp(RFC_SECRET, totp.step_of(at(seconds)), digits=8) == code


def test_step_boundaries():
    assert totp.step_of(at(29.999)) == 0
    assert totp.step_of(at(30)) == 1
    with pytest.raises(ValueError):
        totp.step_of(datetime(2026, 1, 1))


def test_window_boundaries():
    now = at(1_000_000_000)
    t = totp.step_of(now)
    code = lambda s: totp.hotp(RFC_SECRET, s)  # noqa: E731
    for s in (t - 1, t, t + 1):
        assert totp.match(RFC_SECRET, code(s), now, after_step=None) == s
    for s in (t - 2, t + 2):
        assert totp.match(RFC_SECRET, code(s), now, after_step=None) is None
    assert totp.match(RFC_SECRET, code(t), now, after_step=t) is None
    assert totp.match(RFC_SECRET, code(t - 1), now, after_step=t) is None
    assert totp.match(RFC_SECRET, code(t + 1), now, after_step=t) == t + 1
    assert totp.match(RFC_SECRET, "12345", now, after_step=None) is None


def test_normalise():
    assert totp.normalise("123 456") == "123456"
    assert totp.normalise("١٢٣٤٥٦") == "123456"
    assert totp.normalise("۱۲۳۴۵۶") == "123456"
    for bad in ("12345", "1234567", "12345a", "", "      ", "１２３４５６"):
        assert totp.normalise(bad) is None


def test_base32_round_trip():
    secret = totp.new_secret()
    assert len(secret) == 20
    text = totp.to_base32(secret)
    assert "=" not in text and text == text.upper()
    assert totp.from_base32(text) == secret
    assert totp.from_base32(text.lower()) == secret


def test_provisioning_uri():
    uri = totp.provisioning_uri(RFC_SECRET, "a+b@example.test", "AFI")
    parts = urlsplit(uri)
    assert parts.scheme == "otpauth" and parts.netloc == "totp"
    assert unquote(parts.path) == "/AFI:a+b@example.test"
    assert "a+b" not in parts.path and "%2B" in parts.path
    q = parse_qs(parts.query)
    assert q == {
        "secret": [totp.to_base32(RFC_SECRET)],
        "issuer": ["AFI"],
        "algorithm": ["SHA1"],
        "digits": ["6"],
        "period": ["30"],
    }
