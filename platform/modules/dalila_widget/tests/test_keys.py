import logging
from datetime import UTC, datetime

import pytest

from modules.dalila_widget import keys
from modules.dalila_widget.models import AccessRefused, KeyRefused
from modules.dalila_widget.store import MemoryKeyStore

NOW = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


class Audit:
    def __init__(self, fail=False):
        self.events, self.fail = [], fail

    def __call__(self, action, details):
        if self.fail:
            raise RuntimeError("audit down")
        self.events.append((action, details))


def issue(store, audit=None, site="Site one", origins=("https://one.example",), limit=None, default=30):
    return keys.issue(store=store, record_audit=audit or Audit(), site=site, allowed_origins=list(origins),
                      issued_by="admin", rate_limit_per_minute=limit, default_rate_limit=default, now=NOW)


def refusal(fn, *args, **kwargs):
    with pytest.raises((KeyRefused, AccessRefused)) as err:
        fn(*args, **kwargs)
    return err.value.reason


def resolve(store, key, origin, mode="widget"):
    return keys.resolve(store=store, key=key, origin=origin, mode=mode)


class SpyStore(MemoryKeyStore):
    def __init__(self):
        super().__init__()
        self.lookups = 0

    def get(self, key_id):
        self.lookups += 1
        return super().get(key_id)


def test_new_key_shape_and_hash():
    key, key_id, digest = keys.new_key()
    assert key.startswith(f"dlw_{key_id}_") and len(key_id) == 12
    assert digest == keys.hash_key(key) and len(digest) == 64
    assert keys.parse_key(key) == (key_id, key.split("_", 2)[2])


def test_stored_record_holds_hash_never_key():
    store = MemoryKeyStore()
    issued = issue(store)
    stored = store.get(issued.record.key_id)
    assert stored.secret_sha256 == keys.hash_key(issued.key)
    assert issued.key not in stored.model_dump_json()
    assert issued.key not in issued.record.model_dump_json()
    assert "secret_sha256" not in issued.record.model_dump()
    assert issued.record.legacy_origin_only is False


def test_key_round_trips_through_resolve():
    store = MemoryKeyStore()
    issued = issue(store, limit=12)
    access = resolve(store, issued.key, "https://ONE.example:443")
    assert (access.key_id, access.site, access.origin) == (issued.record.key_id, "Site one", "https://one.example")
    assert access.origin_only is False and access.rate_limit_per_minute == 12
    assert access.bucket == issued.record.key_id


def test_changed_character_is_unknown_key():
    store = MemoryKeyStore()
    key = issue(store).key
    last = "A" if key[-1] != "A" else "B"
    assert refusal(resolve, store, key[:-1] + last, "https://one.example") == "unknown_key"


@pytest.mark.parametrize("bad", ["dlw_", "dlw_abc_secret", "dlw_aaaaaaaaaaaa", "dlw_aaaaaaaaaaaa_", "x_aaaaaaaaaaaa_s",
                                 "dlw_AAAAAAAAAAAA_s", "dlw_aaaaaaaaaaaa_se cret", ""])
def test_malformed_key_unknown_without_lookup(bad):
    store = SpyStore()
    assert refusal(resolve, store, bad, "https://one.example") == "unknown_key"
    assert store.lookups == 0


def test_well_formed_unknown_key():
    assert refusal(resolve, MemoryKeyStore(), "dlw_aaaaaaaaaaaa_secret", "https://one.example") == "unknown_key"


def test_revoked_key_refused():
    store = MemoryKeyStore()
    issued = issue(store)
    keys.revoke(store=store, record_audit=Audit(), key_id=issued.record.key_id, revoked_by="boss", now=NOW)
    assert refusal(resolve, store, issued.key, "https://one.example") == "revoked_key"


@pytest.mark.parametrize("count,ok", [(0, False), (1, True), (20, True), (21, False)])
def test_origin_count_boundaries(count, ok):
    origins = [f"https://s{i}.example" for i in range(count)]
    if ok:
        assert len(issue(MemoryKeyStore(), origins=origins).record.allowed_origins) == count
    else:
        assert refusal(issue, MemoryKeyStore(), origins=origins) == ("no_origin" if count == 0 else "too_many_origins")


def test_invalid_origin_refused_and_duplicates_collapsed():
    assert refusal(issue, MemoryKeyStore(), origins=["http://a.example"]) == "invalid_origin"
    rec = issue(MemoryKeyStore(), origins=["https://a.example", "https://A.example:443"]).record
    assert rec.allowed_origins == ["https://a.example"]


@pytest.mark.parametrize("site", ["", "   ", "x" * 201, "a\nb"])
def test_site_invalid(site):
    assert refusal(issue, MemoryKeyStore(), site=site) == "site_invalid"


def test_site_length_boundary():
    assert issue(MemoryKeyStore(), site="x" * 200).record.site == "x" * 200


@pytest.mark.parametrize("limit,ok", [(0, False), (1, True), (600, True), (601, False)])
def test_rate_limit_boundaries(limit, ok):
    if ok:
        assert issue(MemoryKeyStore(), limit=limit).record.rate_limit_per_minute == limit
    else:
        assert refusal(issue, MemoryKeyStore(), limit=limit) == "rate_limit_out_of_range"


def test_rate_limit_none_takes_default():
    assert issue(MemoryKeyStore(), default=42).record.rate_limit_per_minute == 42


def test_origin_taken_then_free_after_revoke():
    store = MemoryKeyStore()
    first = issue(store, origins=["https://a.example", "https://b.example"])
    audit = Audit()
    assert refusal(issue, store, audit, origins=["https://b.example"]) == "origin_taken"
    assert audit.events == []
    keys.revoke(store=store, record_audit=Audit(), key_id=first.record.key_id, revoked_by="boss", now=NOW)
    assert issue(store, origins=["https://b.example"]).record.allowed_origins == ["https://b.example"]


def test_widget_without_key_or_origin():
    store = MemoryKeyStore()
    issued = issue(store)
    assert refusal(resolve, store, None, "https://one.example") == "missing_key"
    assert refusal(resolve, store, issued.key, None) == "origin_not_allowed"
    assert refusal(resolve, store, issued.key, "https://evil.example") == "origin_not_allowed"
    assert refusal(resolve, store, issued.key, "not an origin") == "origin_not_allowed"


def flag(store, key_id, enabled=True, limit=None, default=10, audit=None):
    return keys.set_legacy_origin_only(store=store, record_audit=audit or Audit(), key_id=key_id, enabled=enabled,
                                       set_by="admin", rate_limit_per_minute=limit, default_legacy_limit=default,
                                       now=NOW)


def test_legacy_origin_only_needs_flag():
    store = MemoryKeyStore()
    issued = issue(store)
    assert refusal(resolve, store, None, "https://one.example", "legacy") == "missing_key"
    assert refusal(resolve, store, None, None, "legacy") == "missing_key"
    assert refusal(resolve, store, None, "https://other.example", "legacy") == "missing_key"
    flag(store, issued.record.key_id)
    access = resolve(store, None, "https://one.example", "legacy")
    assert access.origin_only is True and access.rate_limit_per_minute == 10
    assert access.bucket == f"{issued.record.key_id}:origin-only"
    assert refusal(resolve, store, None, None, "legacy") == "missing_key"
    assert refusal(resolve, store, None, "https://other.example", "legacy") == "missing_key"
    assert refusal(resolve, store, None, "https://one.example", "widget") == "missing_key"
    flag(store, issued.record.key_id, enabled=False)
    assert refusal(resolve, store, None, "https://one.example", "legacy") == "missing_key"


def test_legacy_with_key():
    store = MemoryKeyStore()
    issued = issue(store)
    no_origin = resolve(store, issued.key, None, "legacy")
    assert no_origin.origin_only is False and no_origin.origin is None
    assert no_origin.bucket == issued.record.key_id
    assert refusal(resolve, store, issued.key, "https://evil.example", "legacy") == "origin_not_allowed"
    assert resolve(store, issued.key, "https://one.example", "legacy").origin_only is False


def test_flag_limit_rules():
    store = MemoryKeyStore()
    kid = issue(store, limit=20).record.key_id
    assert refusal(flag, store, kid, limit=0) == "rate_limit_out_of_range"
    assert refusal(flag, store, kid, limit=601) == "rate_limit_out_of_range"
    assert refusal(flag, store, kid, limit=21) == "rate_limit_out_of_range"
    assert flag(store, kid, limit=20).legacy_origin_rate_limit_per_minute == 20
    assert flag(store, kid, limit=1).legacy_origin_rate_limit_per_minute == 1
    assert flag(store, kid).legacy_origin_rate_limit_per_minute == 10
    off = flag(store, kid, enabled=False)
    assert off.legacy_origin_only is False and off.legacy_origin_rate_limit_per_minute is None


def test_flag_default_capped_at_key_limit():
    store = MemoryKeyStore()
    kid = issue(store, limit=5).record.key_id
    assert flag(store, kid).legacy_origin_rate_limit_per_minute == 5


def test_flag_refused_on_revoked_and_unknown():
    store = MemoryKeyStore()
    kid = issue(store).record.key_id
    keys.revoke(store=store, record_audit=Audit(), key_id=kid, revoked_by="boss", now=NOW)
    assert refusal(flag, store, kid) == "already_revoked"
    assert refusal(flag, store, "zzzzzzzzzzzz") == "unknown_key"


def test_revoke_unknown_and_twice():
    store = MemoryKeyStore()
    kid = issue(store).record.key_id
    keys.revoke(store=store, record_audit=Audit(), key_id=kid, revoked_by="boss", now=NOW)
    for target, reason in ((kid, "already_revoked"), ("zzzzzzzzzzzz", "unknown_key")):
        assert refusal(keys.revoke, store=store, record_audit=Audit(), key_id=target, revoked_by="b",
                       now=NOW) == reason


def test_audit_events_never_hold_the_key():
    store, audit = MemoryKeyStore(), Audit()
    issued = issue(store, audit)
    kid = issued.record.key_id
    flag(store, kid, audit=audit)
    keys.revoke(store=store, record_audit=audit, key_id=kid, revoked_by="boss", now=NOW)
    assert [action for action, _ in audit.events] == [
        "dalila_widget.key.issued", "dalila_widget.key.legacy_origin_only_set", "dalila_widget.key.revoked"]
    assert audit.events[0][1] == {"key_id": kid, "site": "Site one", "origins": 1}
    assert audit.events[1][1] == {"key_id": kid, "enabled": True, "limit": 10}
    assert issued.key not in repr(audit.events)


def test_audit_failure_stores_nothing():
    store = MemoryKeyStore()
    assert refusal(issue, store, Audit(fail=True)) == "audit_unavailable"
    assert store.list() == []
    kid = issue(store).record.key_id
    assert refusal(keys.revoke, store=store, record_audit=Audit(fail=True), key_id=kid, revoked_by="b",
                   now=NOW) == "audit_unavailable"
    assert store.get(kid).revoked_at is None
    assert refusal(flag, store, kid, audit=Audit(fail=True)) == "audit_unavailable"
    assert store.get(kid).legacy_origin_only is False


def test_store_failure_in_resolve_is_store_unavailable():
    class Broken(MemoryKeyStore):
        def get(self, key_id):
            raise OSError("down")

    assert refusal(resolve, Broken(), "dlw_aaaaaaaaaaaa_secret", "https://one.example") == "store_unavailable"


def test_issue_never_logs_the_key(caplog):
    with caplog.at_level(logging.DEBUG):
        issued = issue(MemoryKeyStore())
    assert issued.key not in caplog.text
