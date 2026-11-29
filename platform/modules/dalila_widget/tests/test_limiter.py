import uuid

import pytest
import redis
from kernel.config import get_settings
from kernel.testing import redis_available

from modules.dalila_widget.limiter import MemoryLimiter, RedisLimiter
from modules.dalila_widget.models import AccessRefused

START = 1_800_000_000 - (1_800_000_000 % 60)  # a window start


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture(params=["memory", "redis"])
def make(request):
    """Returns make(clock) -> limiter and a unique key prefix per test; Redis keys are deleted afterwards."""
    prefix = f"test:dalila_widget:{uuid.uuid4().hex}:"
    if request.param == "redis" and not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")
    url = get_settings().redis_url

    def build(clock):
        return MemoryLimiter(clock) if request.param == "memory" else RedisLimiter(url, clock, prefix=prefix)

    yield build
    if request.param == "redis":
        client = redis.Redis.from_url(url)
        for key in client.scan_iter(match=prefix + "*"):
            client.delete(key)


def test_limit_n_allows_n_and_refuses_next(make):
    limiter = make(Clock(START + 10))
    assert all(limiter.hit("k1", 5).allowed for _ in range(5))
    refused = limiter.hit("k1", 5)
    assert not refused.allowed
    assert refused.retry_after == 50


def test_limit_one(make):
    limiter = make(Clock(START))
    assert limiter.hit("k1", 1).allowed
    refused = limiter.hit("k1", 1)
    assert not refused.allowed
    assert refused.retry_after == 60


def test_last_instant_stays_in_window_and_next_window_opens(make):
    clock = Clock(START)
    limiter = make(clock)
    assert limiter.hit("k1", 1).allowed
    clock.now = START + 59.999
    refused = limiter.hit("k1", 1)
    assert not refused.allowed
    assert refused.retry_after == 1
    clock.now = START + 60
    assert limiter.hit("k1", 1).allowed


def test_retry_after_is_whole_seconds_at_least_one(make):
    clock = Clock(START + 0.5)
    limiter = make(clock)
    limiter.hit("k1", 1)
    assert limiter.hit("k1", 1).retry_after == 60
    clock.now = START + 30.2
    assert limiter.hit("k1", 1).retry_after == 30


def test_buckets_do_not_share_a_count(make):
    limiter = make(Clock(START))
    assert limiter.hit("k1", 1).allowed
    assert limiter.hit("k2", 1).allowed
    assert limiter.hit("k1:origin-only", 1).allowed
    assert not limiter.hit("k1", 1).allowed
    assert not limiter.hit("k1:origin-only", 1).allowed


def test_redis_down_fails_closed():
    limiter = RedisLimiter("redis://127.0.0.1:1/0", Clock(START))
    with pytest.raises(AccessRefused) as caught:
        limiter.hit("k1", 30)
    assert caught.value.reason == "limiter_unavailable"
