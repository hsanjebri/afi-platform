"""identity.visitor_session_ref: a keyed, domain-separated reference to an anonymous Dalila conversation."""
import hashlib
import hmac

import pytest

from modules.identity import contract
from modules.identity.contract import SessionRefKeyMissing
from modules.identity.passwords import hash_token
from modules.identity.settings import MIN_SESSION_REF_KEY_LENGTH, get_session_ref_settings

KEY = "k" * 40  # fake test key
CONVERSATION = "0123456789abcdef0123456789abcdef"
OTHER = "fedcba9876543210fedcba9876543210"


def _set_key(monkeypatch, key: str) -> None:
    monkeypatch.setenv("SESSION_REF_KEY", key)
    get_session_ref_settings.cache_clear()


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    _set_key(monkeypatch, KEY)
    yield
    get_session_ref_settings.cache_clear()


def test_same_conversation_same_ref():
    assert contract.visitor_session_ref(CONVERSATION) == contract.visitor_session_ref(CONVERSATION)


def test_two_conversations_two_refs():
    assert contract.visitor_session_ref(CONVERSATION).ref != contract.visitor_session_ref(OTHER).ref


def test_domain_separated_from_signed_in_ref():
    """The signed-in reference is HMAC(key, hash_token(cookie)); the same bytes without the domain differ."""
    visitor = contract.visitor_session_ref(CONVERSATION)
    assert contract.VISITOR_REF_DOMAIN == "dalila:"
    undomained = hmac.new(KEY.encode(), CONVERSATION.encode(), hashlib.sha256).hexdigest()
    assert visitor.ref != undomained
    assert visitor.ref == hmac.new(KEY.encode(), ("dalila:" + CONVERSATION).encode(), hashlib.sha256).hexdigest()


def test_ref_never_contains_conversation_id():
    ref = contract.visitor_session_ref(CONVERSATION)
    assert CONVERSATION not in ref.ref and CONVERSATION not in ref.model_dump_json().replace(ref.ref, "")


def test_key_fp_matches_signed_in_key_fp():
    ref = contract.visitor_session_ref(CONVERSATION)
    assert ref.key_fp == hashlib.sha256(KEY.encode()).hexdigest()[:8]
    # the signed-in path derives its fingerprint through the same helper
    from modules.identity.session_refs import keyed_ref
    assert keyed_ref(hash_token("a-cookie")).key_fp == ref.key_fp


def test_different_key_different_ref_and_fp(monkeypatch):
    first = contract.visitor_session_ref(CONVERSATION)
    _set_key(monkeypatch, "o" * 40)
    second = contract.visitor_session_ref(CONVERSATION)
    assert first.ref != second.ref and first.key_fp != second.key_fp


@pytest.mark.parametrize("key", ["", "   ", "k" * (MIN_SESSION_REF_KEY_LENGTH - 1)])
def test_missing_or_short_key_raises(monkeypatch, key):
    _set_key(monkeypatch, key)
    with pytest.raises(SessionRefKeyMissing):
        contract.visitor_session_ref(CONVERSATION)


def test_key_31_chars_raises_32_chars_works(monkeypatch):
    _set_key(monkeypatch, "k" * 31)
    with pytest.raises(SessionRefKeyMissing):
        contract.visitor_session_ref(CONVERSATION)
    _set_key(monkeypatch, "k" * 32)
    assert len(contract.visitor_session_ref(CONVERSATION).ref) == 64


@pytest.mark.parametrize("bad", ["", "abc", "0" * 31, "0" * 33, "G" * 32, "A" * 32, "0123456789abcdef0123456789abcde-"])
def test_bad_conversation_id_rejected(bad):
    with pytest.raises(ValueError):
        contract.visitor_session_ref(bad)


def test_bad_id_rejected_before_the_key_is_read(monkeypatch):
    _set_key(monkeypatch, "")
    with pytest.raises(ValueError):
        contract.visitor_session_ref("nope")
