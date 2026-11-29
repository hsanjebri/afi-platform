"""RedisLimiter against a live Redis: shared caps, expiry boundaries, the epoch and its grace (#23).

The store takes an exact clock (milliseconds) so every boundary is tested to the millisecond."""
from __future__ import annotations

import uuid

import pytest
import redis

from kernel.config import get_settings
from kernel.testing import redis_available
from modules.inference.limiter import RedisLeaseStore, RedisLimiter
from modules.inference.tests.limiter_helpers import capped

pytestmark = [
    pytest.mark.redis,
    pytest.mark.skipif(not redis_available(), reason="Redis unreachable"),
]

T0 = 1_700_000_000_000
GRACE_S = 10.0
MARGIN_S = 5.0


class Env:
    def __init__(self) -> None:
        self.prefix = f"afi_test:limit:{uuid.uuid4().hex}:"
        self.now = T0
        self.raw = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)

    def store(self) -> RedisLeaseStore:
        return RedisLeaseStore(get_settings().redis_url, prefix=self.prefix, now_ms=lambda: self.now)

    def limiter(self) -> RedisLimiter:
        return RedisLimiter(self.store(), grace_s=GRACE_S, lease_margin_s=MARGIN_S)

    def keys(self) -> set[str]:
        return set(self.raw.scan_iter(match=self.prefix + "*"))

    def flush(self) -> None:
        for key in self.keys():
            self.raw.delete(key)


@pytest.fixture
def env():
    e = Env()
    yield e
    e.flush()
    e.raw.close()


def _settle(env, limiter, model):
    """Create the epoch, then let its grace pass: the counts are exact from here."""
    limiter.acquire(model, "live", 1.0).release()
    env.now += int(GRACE_S * 1000)


def test_two_limiters_on_one_store_share_the_cap(env):
    model = capped(cap=2, reserve=0)
    a, b = env.limiter(), env.limiter()
    _settle(env, a, model)
    first, second = a.acquire(model, "live", 1.0), b.acquire(model, "live", 1.0)
    assert first is not None and second is not None
    assert a.acquire(model, "live", 1.0) is None and b.acquire(model, "live", 1.0) is None
    first.release()
    assert b.acquire(model, "live", 1.0) is not None


def test_background_is_held_to_cap_minus_reserve_across_processes(env):
    model = capped(cap=3, reserve=1)
    a, b = env.limiter(), env.limiter()
    _settle(env, a, model)
    assert a.acquire(model, "background", 1.0) is not None
    assert b.acquire(model, "background", 1.0) is not None
    assert a.acquire(model, "background", 1.0) is None          # limit 2 reached
    assert b.acquire(model, "live", 1.0) is not None            # the reserved place is live's


def test_an_expired_lease_is_reclaimed_exactly_at_its_expiry(env):
    model = capped(cap=1, reserve=0)
    limiter = env.limiter()
    _settle(env, limiter, model)
    taken_at = env.now
    assert limiter.acquire(model, "live", 1.0) is not None      # lives (1 + 5 margin) seconds, never released
    env.now = taken_at + 6000 - 1
    assert limiter.acquire(model, "live", 1.0) is None          # 1 ms before the expiry: still held
    env.now = taken_at + 6000
    assert limiter.acquire(model, "live", 1.0) is not None      # at the expiry: reclaimed


def test_hold_s_stretches_the_lease_for_a_stream(env):
    model = capped(cap=1, reserve=0)
    limiter = env.limiter()
    _settle(env, limiter, model)
    taken_at = env.now
    assert limiter.acquire(model, "live", 1.0, hold_s=60.0) is not None
    env.now = taken_at + 60_000 + 5000 - 1
    assert limiter.acquire(model, "live", 1.0) is None
    env.now = taken_at + 60_000 + 5000
    assert limiter.acquire(model, "live", 1.0) is not None


def test_lost_keys_while_background_runs_refuses_second_background_until_grace_ends(env):
    model = capped(cap=3, reserve=1)
    limiter = env.limiter()
    _settle(env, limiter, model)
    assert limiter.acquire(model, "background", 1.0) is not None   # a night call is running
    env.flush()                                                    # Redis lost every key
    env.now += 100
    restarted = env.now
    grace_ms = int(GRACE_S * 1000)
    assert limiter.acquire(model, "background", 1.0) is None       # the count is 0, yet refused: grace
    env.now = restarted + grace_ms - 1
    assert limiter.acquire(model, "background", 1.0) is None       # 1 ms before the end of the grace
    env.now = restarted + grace_ms
    assert limiter.acquire(model, "background", 1.0) is not None   # grace over: counting is exact again


def test_live_admitted_up_to_max_during_grace(env):
    model = capped(cap=3, reserve=1)
    limiter = env.limiter()
    _settle(env, limiter, model)
    env.flush()
    leases = [limiter.acquire(model, "live", 1.0) for _ in range(3)]
    assert all(lease is not None for lease in leases)
    assert limiter.acquire(model, "live", 1.0) is None             # max_concurrent, not more
    assert limiter.acquire(model, "background", 1.0) is None


def test_the_grace_covers_every_limited_model(env):
    a, b = capped("fake.a", cap=3, reserve=1), capped("fake.b", cap=3, reserve=1)
    limiter = env.limiter()
    _settle(env, limiter, a)
    env.flush()
    assert limiter.acquire(a, "background", 1.0) is None
    assert limiter.acquire(b, "background", 1.0) is None


def test_keys_hold_only_the_model_id_and_the_class(env):
    model = capped("fake.a", cap=3, reserve=1)
    limiter = env.limiter()
    _settle(env, limiter, model)
    limiter.acquire(model, "live", 1.0)
    limiter.acquire(model, "background", 1.0)
    names = {k.removeprefix(env.prefix) for k in env.keys()}
    assert names == {"fake.a:live", "fake.a:background", "epoch"}
    for key in (env.prefix + "fake.a:live", env.prefix + "fake.a:background"):
        members = env.raw.zrange(key, 0, -1)
        assert members and all(len(m) == 32 and set(m) <= set("0123456789abcdef") for m in members)


def test_release_removes_the_member(env):
    model = capped(cap=2, reserve=0)
    limiter = env.limiter()
    _settle(env, limiter, model)
    lease = limiter.acquire(model, "live", 1.0)
    assert env.raw.zcard(env.prefix + f"{model.id}:live") == 1
    lease.release()
    assert env.raw.zcard(env.prefix + f"{model.id}:live") == 0


def test_with_redis_time_a_lease_is_taken_and_released(env):
    model = capped(cap=1, reserve=0)
    limiter = RedisLimiter(RedisLeaseStore(get_settings().redis_url, prefix=env.prefix), grace_s=0.0001,
                           lease_margin_s=MARGIN_S)
    lease = limiter.acquire(model, "live", 1.0)
    assert lease is not None and limiter.acquire(model, "live", 1.0) is None
    lease.release()
    assert limiter.acquire(model, "live", 1.0) is not None
