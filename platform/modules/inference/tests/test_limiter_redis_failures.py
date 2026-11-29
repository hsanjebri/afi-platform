"""The shared limiter when its store fails, stalls or is replaced by the in-process fallback (#23).

No Redis needed: the store is a scripted double. Rules under test are D6.2 and D6.3."""
import threading
import time

from modules.inference.limiter import RedisLimiter
from modules.inference.tests.limiter_helpers import ScriptedStore, capped


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _limiter(store, clock=None, **kw):
    kw.setdefault("grace_s", 10.0)
    kw.setdefault("breaker_s", 30.0)
    kw.setdefault("release_timeout_s", 0.05)
    return RedisLimiter(store, clock=clock or Clock(), **kw)


def test_redis_lease_held_then_redis_fails_no_memory_lease():
    store, model = ScriptedStore(), capped(cap=5, reserve=1)
    limiter = _limiter(store)
    first = limiter.acquire(model, "live", 1.0)
    assert first is not None and limiter.held() == {"redis": 1, "memory": 0}
    store.fail = True
    assert limiter.acquire(model, "live", 1.0) is None          # live is busy too
    assert limiter.acquire(model, "background", 1.0) is None
    assert limiter.held() == {"redis": 1, "memory": 0}          # no lease came from the fallback


def test_no_redis_lease_held_and_redis_down_uses_the_memory_fallback_per_process():
    store, model = ScriptedStore(), capped(cap=1, reserve=0)
    store.fail = True
    limiter = _limiter(store)
    lease = limiter.acquire(model, "live", 1.0)
    assert lease is not None and limiter.held() == {"redis": 0, "memory": 1}
    assert limiter.acquire(model, "live", 1.0) is None          # the fallback still enforces the cap
    lease.release()
    assert limiter.held() == {"redis": 0, "memory": 0}


def test_memory_lease_held_blocks_switch_to_redis():
    store, model, clock = ScriptedStore(), capped(cap=5, reserve=1), Clock()
    store.fail = True
    limiter = _limiter(store, clock, breaker_s=5.0)
    first = limiter.acquire(model, "live", 1.0)
    assert limiter.held() == {"redis": 0, "memory": 1}
    store.fail = False
    clock.now += 5.0                                            # the breaker is over: Redis is reachable again
    calls = store.acquires
    second = limiter.acquire(model, "live", 1.0)
    assert limiter.held() == {"redis": 0, "memory": 2} and store.acquires == calls
    first.release()
    second.release()
    third = limiter.acquire(model, "live", 1.0)                 # no fallback lease left: back to Redis
    assert limiter.held() == {"redis": 1, "memory": 0} and store.acquires == calls + 1
    third.release()


def test_breaker_skips_the_store_after_a_failure():
    store, model, clock = ScriptedStore(), capped(cap=5, reserve=1), Clock()
    store.fail = True
    limiter = _limiter(store, clock, breaker_s=30.0)
    limiter.acquire(model, "live", 1.0).release()
    calls = store.acquires
    limiter.acquire(model, "live", 1.0).release()
    assert store.acquires == calls
    clock.now += 30.0
    store.fail = False
    limiter.acquire(model, "live", 1.0).release()
    assert store.acquires == calls + 1


def test_stalled_store_deadline_0_01_returns_busy_within_budget():
    store, model = ScriptedStore(), capped(cap=5, reserve=1)
    limiter = _limiter(store)
    held = limiter.acquire(model, "live", 1.0)                  # a Redis lease, taken while the store is fine
    release_hold = threading.Event()
    store.stall = release_hold
    try:
        started = time.monotonic()
        refused = limiter.acquire(model, "live", 0.01)
        elapsed = time.monotonic() - started
        assert refused is None                                  # holds a Redis lease: busy, not the fallback
        assert elapsed < 0.01 + 0.15                            # the budget plus a small tolerance
        late = time.monotonic()
        held.release()                                          # the late release is swallowed, bounded
        assert time.monotonic() - late < 0.05 + 0.15
        assert limiter.held() == {"redis": 0, "memory": 0}
        assert held.release() is None
    finally:
        release_hold.set()


def test_stalled_store_with_no_lease_falls_back_inside_the_budget():
    store, model = ScriptedStore(), capped(cap=5, reserve=1)
    store.stall = threading.Event()
    limiter = _limiter(store)
    try:
        started = time.monotonic()
        lease = limiter.acquire(model, "live", 0.01)
        assert time.monotonic() - started < 0.01 + 0.15
        assert lease is not None and limiter.held() == {"redis": 0, "memory": 1}
    finally:
        store.stall.set()


def test_an_uncapped_model_never_touches_the_store():
    store = ScriptedStore()
    limiter = _limiter(store)
    limiter.acquire(capped(cap=None), "background", 1.0).release()
    assert store.acquires == 0


def test_a_zero_background_limit_is_refused_without_touching_the_store():
    store = ScriptedStore()
    limiter = _limiter(store)
    assert limiter.acquire(capped(cap=2, reserve=2), "background", 1.0) is None
    assert store.acquires == 0 and limiter.held() == {"redis": 0, "memory": 0}


def test_a_full_model_is_refused_by_redis_and_does_not_leak_a_count():
    store, model = ScriptedStore(), capped(cap=1, reserve=0)
    limiter = _limiter(store)
    first = limiter.acquire(model, "live", 1.0)
    assert limiter.acquire(model, "live", 1.0) is None
    assert limiter.held() == {"redis": 1, "memory": 0}
    first.release()
    assert limiter.held() == {"redis": 0, "memory": 0}
