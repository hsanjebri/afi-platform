"""Behavioural cases every `KeyStore` must pass. Each case takes a fresh, empty store; the memory store runs them in
its own test file, the SQL store runs the same functions unchanged. All sites, origins and hashes are invented."""
from datetime import UTC, datetime, timedelta

import pytest

from modules.dalila_widget.models import KeyRefused, StoredKey

T0 = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


def record(key_id="aaaaaaaaaaaa", origins=("https://one.example",), at=T0, site="Site one", limit=30) -> StoredKey:
    return StoredKey(
        key_id=key_id, site=site, allowed_origins=list(origins), rate_limit_per_minute=limit,
        issued_at=at, issued_by="admin", secret_sha256=key_id * 5 + "0000",
    )


def case_insert_get_round_trip(store):
    rec = record()
    store.insert(rec)
    assert store.get("aaaaaaaaaaaa") == rec
    assert store.get("bbbbbbbbbbbb") is None


def case_list_ordered_by_issued_at(store):
    later = record("cccccccccccc", ("https://c.example",), at=T0 + timedelta(hours=2))
    first = record("aaaaaaaaaaaa", ("https://a.example",), at=T0)
    middle = record("bbbbbbbbbbbb", ("https://b.example",), at=T0 + timedelta(hours=1))
    for rec in (later, first, middle):
        store.insert(rec)
    assert [r.key_id for r in store.list()] == ["aaaaaaaaaaaa", "bbbbbbbbbbbb", "cccccccccccc"]


def case_revoke_sets_revoked_fields(store):
    store.insert(record())
    at = T0 + timedelta(days=1)
    revoked = store.revoke("aaaaaaaaaaaa", at, "boss")
    assert revoked.revoked_at == at and revoked.revoked_by == "boss"
    assert store.get("aaaaaaaaaaaa") == revoked


def case_revoke_unknown_refused(store):
    with pytest.raises(KeyRefused) as err:
        store.revoke("zzzzzzzzzzzz", T0, "boss")
    assert err.value.reason == "unknown_key"


def case_second_revoke_refused(store):
    store.insert(record())
    first = store.revoke("aaaaaaaaaaaa", T0 + timedelta(days=1), "boss")
    with pytest.raises(KeyRefused) as err:
        store.revoke("aaaaaaaaaaaa", T0 + timedelta(days=2), "other")
    assert err.value.reason == "already_revoked"
    assert store.get("aaaaaaaaaaaa") == first  # the first revocation stands


def case_find_active_by_origin(store):
    store.insert(record(origins=("https://one.example", "https://two.example")))
    found = store.find_active_by_origin("https://two.example")
    assert found is not None and found.key_id == "aaaaaaaaaaaa"
    assert store.find_active_by_origin("https://three.example") is None


def case_find_ignores_revoked(store):
    store.insert(record())
    store.revoke("aaaaaaaaaaaa", T0 + timedelta(days=1), "boss")
    assert store.find_active_by_origin("https://one.example") is None


def case_origin_taken_by_active_key(store):
    store.insert(record("aaaaaaaaaaaa", ("https://one.example", "https://shared.example")))
    with pytest.raises(KeyRefused) as err:
        store.insert(record("bbbbbbbbbbbb", ("https://two.example", "https://shared.example")))
    assert err.value.reason == "origin_taken"
    assert store.get("bbbbbbbbbbbb") is None  # nothing stored, not even the free origin
    assert store.find_active_by_origin("https://two.example") is None


def case_origin_free_after_revoke(store):
    store.insert(record("aaaaaaaaaaaa", ("https://one.example",)))
    store.revoke("aaaaaaaaaaaa", T0 + timedelta(days=1), "boss")
    store.insert(record("bbbbbbbbbbbb", ("https://one.example",), at=T0 + timedelta(days=2)))
    found = store.find_active_by_origin("https://one.example")
    assert found is not None and found.key_id == "bbbbbbbbbbbb"


def case_new_record_not_legacy_origin_only(store):
    store.insert(record())
    got = store.get("aaaaaaaaaaaa")
    assert got.legacy_origin_only is False and got.legacy_origin_rate_limit_per_minute is None


def case_set_legacy_origin_only_round_trip(store):
    store.insert(record())
    on = store.set_legacy_origin_only("aaaaaaaaaaaa", True, 7)
    assert on.legacy_origin_only is True and on.legacy_origin_rate_limit_per_minute == 7
    assert store.get("aaaaaaaaaaaa") == on
    off = store.set_legacy_origin_only("aaaaaaaaaaaa", False, None)
    assert off.legacy_origin_only is False
    assert store.get("aaaaaaaaaaaa") == off


def case_set_legacy_origin_only_unknown_refused(store):
    with pytest.raises(KeyRefused) as err:
        store.set_legacy_origin_only("zzzzzzzzzzzz", True, None)
    assert err.value.reason == "unknown_key"


def case_set_legacy_origin_only_revoked_refused(store):
    store.insert(record())
    store.revoke("aaaaaaaaaaaa", T0 + timedelta(days=1), "boss")
    with pytest.raises(KeyRefused) as err:
        store.set_legacy_origin_only("aaaaaaaaaaaa", True, None)
    assert err.value.reason == "already_revoked"
    assert store.get("aaaaaaaaaaaa").legacy_origin_only is False


ALL_CASES = [
    case_insert_get_round_trip, case_list_ordered_by_issued_at, case_revoke_sets_revoked_fields,
    case_revoke_unknown_refused, case_second_revoke_refused, case_find_active_by_origin, case_find_ignores_revoked,
    case_origin_taken_by_active_key, case_origin_free_after_revoke, case_new_record_not_legacy_origin_only,
    case_set_legacy_origin_only_round_trip, case_set_legacy_origin_only_unknown_refused,
    case_set_legacy_origin_only_revoked_refused,
]
