from datetime import UTC, datetime

import pytest

from modules.dalila_widget import service
from modules.dalila_widget.limiter import MemoryLimiter
from modules.dalila_widget.models import AccessRefused
from modules.dalila_widget.store import MemoryKeyStore

NOW = datetime(2026, 1, 1, tzinfo=UTC)
START = 1_800_000_000 - (1_800_000_000 % 60)
ORIGIN = "https://one.example"


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(monkeypatch):
    store, clock = MemoryKeyStore(), Clock(START + 1.0)
    limiter = MemoryLimiter(clock)
    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    monkeypatch.setattr(service.audit, "record", lambda event: event)
    return store, clock


def issue(limit=3, origin=ORIGIN):
    return service.issue_site_key(site="One", allowed_origins=[origin], issued_by="admin",
                                  rate_limit_per_minute=limit, now=NOW)


def refused(**kwargs):
    with pytest.raises(AccessRefused) as err:
        service.authorize(**kwargs)
    return err.value


def test_revoked_key_refused(env):
    issued = issue()
    service.revoke_site_key(key_id=issued.record.key_id, revoked_by="admin", now=NOW)
    assert refused(key=issued.key, origin=ORIGIN, mode="widget").reason == "revoked_key"


def test_wrong_origin_refused(env):
    issued = issue(limit=1)
    assert refused(key=issued.key, origin="https://other.example", mode="widget").reason == "origin_not_allowed"
    # quota untouched: the one allowed request still passes
    assert service.authorize(key=issued.key, origin=ORIGIN, mode="widget").key_id == issued.record.key_id


def test_rate_limit_boundary(env):
    _, clock = env
    issued = issue(limit=3)
    for _ in range(3):
        service.authorize(key=issued.key, origin=ORIGIN, mode="widget")
    clock.t = START + 59.0
    err = refused(key=issued.key, origin=ORIGIN, mode="widget")
    assert err.reason == "rate_limited" and err.retry_after == 1
    clock.t = START + 60.0
    service.authorize(key=issued.key, origin=ORIGIN, mode="widget")


def test_limiter_down_fails_closed(env, monkeypatch):
    issued = issue()

    class Down:
        def hit(self, bucket, limit):
            raise RuntimeError("down")

    monkeypatch.setattr(service, "limiter", lambda: Down())
    assert refused(key=issued.key, origin=ORIGIN, mode="widget").reason == "limiter_unavailable"


def test_legacy_origin_only_refused_without_flag(env):
    issued = issue(limit=1)
    assert refused(key=None, origin=ORIGIN, mode="legacy").reason == "missing_key"
    # no quota spent
    service.authorize(key=issued.key, origin=ORIGIN, mode="widget")


def test_legacy_origin_only_with_flag_answered_and_limited(env):
    issued = issue(limit=5)
    key_id = issued.record.key_id
    service.set_legacy_origin_only(key_id=key_id, enabled=True, set_by="admin", rate_limit_per_minute=2, now=NOW)
    assert service.authorize(key=None, origin=ORIGIN, mode="legacy").key_id == key_id
    service.authorize(key=None, origin=ORIGIN, mode="legacy")
    assert refused(key=None, origin=ORIGIN, mode="legacy").reason == "rate_limited"
    for _ in range(5):  # the key's own bucket is separate
        service.authorize(key=issued.key, origin=ORIGIN, mode="legacy")
    service.set_legacy_origin_only(key_id=key_id, enabled=False, set_by="admin", now=NOW)
    assert refused(key=None, origin=ORIGIN, mode="legacy").reason == "missing_key"


def test_preflight_origin(env):
    issued = issue()
    assert service.allowed_preflight_origin("HTTPS://One.example:443") == ORIGIN
    assert service.allowed_preflight_origin("https://other.example") is None
    assert service.allowed_preflight_origin(None) is None
    assert service.allowed_preflight_origin("null") is None
    service.revoke_site_key(key_id=issued.record.key_id, revoked_by="admin", now=NOW)
    assert service.allowed_preflight_origin(ORIGIN) is None


def test_missing_key_widget(env):
    assert refused(key=None, origin=ORIGIN, mode="widget").reason == "missing_key"
