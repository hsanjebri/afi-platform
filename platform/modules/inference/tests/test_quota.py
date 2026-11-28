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
