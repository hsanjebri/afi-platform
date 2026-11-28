"""The monthly quota: cap, reserve, month rollover and counter failure. No network."""
from datetime import UTC, datetime

import pytest

from modules.inference.quota import MemoryCounter, MonthlyQuota


class Clock:
    def __init__(self, when: datetime):
        self.when = when

    def __call__(self) -> datetime:
        return self.when


def quota(monthly=5, reserve=2, use_reserve=False, counter=None, clock=None):
    return MonthlyQuota("cohere", monthly, reserve, use_reserve, counter or MemoryCounter(),
                        now=clock or Clock(datetime(2026, 11, 28, tzinfo=UTC)))


def admitted(q, n):
    return [q.try_acquire() for _ in range(n)]


def test_reserve_is_kept_back():
    q = quota(monthly=5, reserve=2)
    assert q.limit == 3
    assert admitted(q, 5) == [True, True, True, False, False]
    assert q.used() == 3  # refused calls are not counted


def test_reserve_in_use_runs_to_the_cap():
    counter = MemoryCounter()
    admitted(quota(counter=counter), 3)  # the normal days used everything but the reserve
    demo_day = quota(use_reserve=True, counter=counter)
    assert demo_day.limit == 5
    assert admitted(demo_day, 3) == [True, True, False]
    assert demo_day.used() == 5


@pytest.mark.parametrize("monthly,reserve,limit", [(0, 0, 0), (3, 5, 0), (3, 3, 0), (4, 3, 1), (1000, 100, 900)])
def test_limit_boundaries(monthly, reserve, limit):
    q = quota(monthly=monthly, reserve=reserve)
    assert q.limit == limit
    assert admitted(q, limit + 1) == [True] * limit + [False]


def test_new_month_starts_from_zero():
    clock = Clock(datetime(2026, 11, 30, 23, 59, tzinfo=UTC))
    q = quota(monthly=1, reserve=0, clock=clock)
    assert admitted(q, 2) == [True, False]
    clock.when = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    assert q.try_acquire() is True


class BrokenCounter:
    def get(self, key):
        raise ConnectionError("redis down")

    def incr(self, key):
        raise ConnectionError("redis down")


def test_counter_failure_falls_back_to_memory_and_still_caps(caplog):
    q = quota(monthly=2, reserve=0, counter=BrokenCounter())
    assert admitted(q, 3) == [True, True, False]
    assert "quota counter unavailable" in caplog.text and "redis down" not in caplog.text


def test_negative_figures_refused():
    with pytest.raises(ValueError):
        quota(monthly=-1)
    with pytest.raises(ValueError):
        quota(reserve=-1)


def test_key_names_model_and_month():
    counter = MemoryCounter()
    quota(counter=counter).try_acquire()
    assert counter.get("inference:quota:cohere:2026-11") == 1


# ---- the breaker (#207) ----

class CountingBroken(BrokenCounter):
    def __init__(self):
        self.tries = 0

    def get(self, key):
        self.tries += 1
        return super().get(key)

    def incr(self, key):
        self.tries += 1
        return super().incr(key)


class Mono:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def breaker_quota(counter, mono, monthly=100, breaker_s=30.0):
    return MonthlyQuota("cohere", monthly, 0, False, counter, breaker_s=breaker_s, clock=mono,
                        now=Clock(datetime(2026, 11, 28, tzinfo=UTC)))


def test_one_redis_try_per_breaker_window():
    counter, mono = CountingBroken(), Mono()
    q = breaker_quota(counter, mono)
    assert admitted(q, 5) == [True] * 5
    assert counter.tries == 1  # the first get fails and opens the breaker; nothing else touches Redis
    mono.t = 29.9
    q.try_acquire()
    assert counter.tries == 1
    mono.t = 30.0  # window over: Redis is tried again, once
    q.try_acquire()
    assert counter.tries == 2
    assert q.used() == 7  # counted in memory throughout


def test_cap_holds_while_the_breaker_is_open():
    q = breaker_quota(CountingBroken(), Mono(), monthly=3)
    assert admitted(q, 4) == [True, True, True, False]


def test_redis_back_after_the_window_is_used_again():
    class Flaky(MemoryCounter):
        down = True

        def get(self, key):
            if self.down:
                raise ConnectionError("down")
            return super().get(key)

        def incr(self, key):
            if self.down:
                raise ConnectionError("down")
            return super().incr(key)

    redis, mono = Flaky(), Mono()
    q = breaker_quota(redis, mono)
    q.try_acquire()  # memory
    redis.down = False
    mono.t = 31
    q.try_acquire()
    assert redis.get("inference:quota:cohere:2026-11") == 1


def test_zero_breaker_tries_redis_every_time():
    counter = CountingBroken()
    q = breaker_quota(counter, Mono(), breaker_s=0)
    admitted(q, 2)
    assert counter.tries == 4  # get and incr, twice


def test_negative_breaker_refused():
    with pytest.raises(ValueError):
        MonthlyQuota("cohere", 1, 0, False, MemoryCounter(), breaker_s=-1)
