"""The in-process limiter: cap boundaries, the live reserve, release (#23)."""
import threading

import pytest

from modules.inference.adapters.base import ProviderError
from modules.inference.limiter import MemoryLimiter, limit_for, with_lease
from modules.inference.tests.limiter_helpers import capped


def _fill(limiter, model, priority, n):
    leases = [limiter.acquire(model, priority, 1.0) for _ in range(n)]
    assert all(lease is not None for lease in leases)
    return leases


def test_limits_per_class():
    model = capped(cap=3, reserve=1)
    assert limit_for(model, "live") == 3
    assert limit_for(model, "background") == 2
    assert limit_for(capped(cap=None), "background") is None
    assert limit_for(capped(cap=1, reserve=1), "background") == 0


def test_live_boundary_cap_minus_one_cap_and_cap_plus_one():
    limiter, model = MemoryLimiter(), capped(cap=3, reserve=1)
    _fill(limiter, model, "live", 2)                       # cap - 1 held: the next is admitted
    assert limiter.acquire(model, "live", 1.0) is not None  # the cap-th
    assert limiter.acquire(model, "live", 1.0) is None      # cap + 1 refused
    assert limiter.held(model.id) == 3


def test_background_stops_at_cap_minus_reserve():
    limiter, model = MemoryLimiter(), capped(cap=3, reserve=1)
    _fill(limiter, model, "background", 1)                    # limit - 1 held
    assert limiter.acquire(model, "background", 1.0) is not None   # reaches the limit (2)
    assert limiter.acquire(model, "background", 1.0) is None       # the limit is refused
    assert limiter.acquire(model, "live", 1.0) is not None         # the reserved place is still live's


def test_live_is_admitted_while_background_is_refused():
    limiter, model = MemoryLimiter(), capped(cap=2, reserve=1)
    _fill(limiter, model, "background", 1)
    assert limiter.acquire(model, "background", 1.0) is None
    assert limiter.acquire(model, "live", 1.0) is not None
    assert limiter.acquire(model, "live", 1.0) is None


def test_background_never_takes_the_reserved_place_even_when_empty():
    limiter, model = MemoryLimiter(), capped(cap=1, reserve=1)
    assert limiter.acquire(model, "background", 1.0) is None
    assert limiter.acquire(model, "live", 1.0) is not None


def test_reserve_zero_lets_background_fill_the_cap():
    limiter, model = MemoryLimiter(), capped(cap=2, reserve=0)
    _fill(limiter, model, "background", 2)
    assert limiter.acquire(model, "background", 1.0) is None


def test_release_frees_a_place():
    limiter, model = MemoryLimiter(), capped(cap=1, reserve=0)
    lease = limiter.acquire(model, "live", 1.0)
    assert limiter.acquire(model, "live", 1.0) is None
    lease.release()
    assert limiter.acquire(model, "live", 1.0) is not None


def test_double_release_frees_only_one_place():
    limiter, model = MemoryLimiter(), capped(cap=2, reserve=0)
    first, _second = _fill(limiter, model, "live", 2)
    first.release()
    first.release()
    assert limiter.held(model.id) == 1
    assert limiter.acquire(model, "live", 1.0) is not None
    assert limiter.acquire(model, "live", 1.0) is None


def test_an_uncapped_model_is_never_refused_and_counts_nothing():
    limiter, model = MemoryLimiter(), capped(cap=None)
    leases = _fill(limiter, model, "background", 50)
    assert limiter.held(model.id) == 0
    for lease in leases:
        lease.release()


def test_models_do_not_share_places():
    limiter = MemoryLimiter()
    a, b = capped("fake.a", cap=1, reserve=0), capped("fake.b", cap=1, reserve=0)
    assert limiter.acquire(a, "live", 1.0) is not None
    assert limiter.acquire(b, "live", 1.0) is not None


def test_a_raising_attempt_still_releases():
    limiter, model = MemoryLimiter(), capped(cap=1, reserve=0)
    with pytest.raises(RuntimeError):
        with_lease(limiter, model, "live", 1.0, lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert limiter.held(model.id) == 0


def test_with_lease_refuses_as_busy_without_running():
    limiter, model = MemoryLimiter(), capped(cap=1, reserve=0)
    limiter.acquire(model, "live", 1.0)
    ran = []
    with pytest.raises(ProviderError) as info:
        with_lease(limiter, model, "live", 1.0, lambda: ran.append(1))
    assert info.value.kind == "busy" and not info.value.retryable and ran == []


def test_threads_never_exceed_the_cap():
    limiter, model = MemoryLimiter(), capped(cap=3, reserve=0)
    granted, barrier = [], threading.Barrier(12)

    def worker():
        barrier.wait()
        lease = limiter.acquire(model, "live", 1.0)
        if lease is not None:
            granted.append(lease)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(granted) == 3
