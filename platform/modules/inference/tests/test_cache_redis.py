"""RedisCache against a live Redis. Keys live under a unique prefix and are deleted one by one."""

from __future__ import annotations

import time
import uuid

import pytest
import redis

from kernel.config import get_settings
from kernel.testing import redis_available
from modules.inference.cache import BoundedCache, RedisCache, cache_key, cacheable

pytestmark = [
    pytest.mark.redis,
    pytest.mark.skipif(not redis_available(), reason="Redis unreachable"),
]


@pytest.fixture
def prefix():
    return f"afi_test:inference:{uuid.uuid4().hex}:"


def _raw():
    return redis.Redis.from_url(get_settings().redis_url, decode_responses=True)


def test_round_trip_and_ttl(prefix):
    cache = RedisCache(get_settings().redis_url, prefix=prefix)
    raw = _raw()
    try:
        assert cache.get("k") is None
        cache.set("k", "value", 30)
        assert cache.get("k") == "value"
        assert 0 < raw.ttl(prefix + "k") <= 30
        cache.set("short", "x", 1)
        time.sleep(1.2)
        assert cache.get("short") is None
    finally:
        raw.delete(prefix + "k", prefix + "short")
        raw.close()


def test_only_cacheable_calls_write_keys(prefix):
    bounded = BoundedCache(RedisCache(get_settings().redis_url, prefix=prefix), breaker_s=10)
    raw = _raw()
    created = []
    calls = [
        ("generate", "public", 0.0),
        ("generate", "internal", 0.0),
        ("generate", "internal", 0.5),
        ("generate", "confidential", 0.0),
        ("generate", "personal", 0.0),
        ("generate", None, 0.0),
        ("stream", "public", 0.0),
        ("decide", "public", None),
        ("decide", "confidential", None),
        ("embed", "internal", None),
        ("embed", None, None),
    ]
    try:
        expected = set()
        for i, (operation, level, temperature) in enumerate(calls):
            key = cache_key(operation=operation, fingerprint="fp", request_json=str(i))
            created.append(prefix + key)
            if cacheable(operation, level, temperature=temperature):
                bounded.set(key, "v", 30, limit_s=1)
                expected.add(prefix + key)
        present = {k for k in created if raw.exists(k)}
        assert present == expected and len(expected) == 4
        assert bounded.errors == bounded.timeouts == 0
    finally:
        if created:
            raw.delete(*created)
        raw.close()
