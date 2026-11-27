import time
from uuid import uuid4

import pytest
import redis

from kernel.config import get_settings
from kernel.testing import redis_available, temporary_stream


def _skip_without_redis():
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")


def test_redis_available_false_on_unreachable():
    started = time.monotonic()
    assert redis_available("redis://127.0.0.1:1/0") is False
    assert time.monotonic() - started < 2


def test_temporary_stream_names_are_unique():
    with temporary_stream() as first, temporary_stream() as second:
        assert first != second
        assert first.startswith("afi_test:events:")


@pytest.mark.redis
@pytest.mark.parametrize("fail", [False, True])
def test_temporary_stream_deletes_only_its_keys(fail):
    _skip_without_redis()
    client = redis.Redis.from_url(get_settings().redis_url)
    other = f"afi_test:other:{uuid4().hex}"
    try:
        client.set(other, "1")
        try:
            with temporary_stream() as name:
                client.xadd(name, {"event": "x"})
                client.xadd(f"{name}:dead", {"event": "x"})
                client.hset(f"{name}:failures", "g:1-0", 1)
                assert client.exists(name, f"{name}:dead", f"{name}:failures") == 3
                if fail:
                    raise RuntimeError("boom")
        except RuntimeError:
            assert fail
        assert client.exists(name, f"{name}:dead", f"{name}:failures") == 0
        assert client.exists(other) == 1
    finally:
        client.delete(other)
        client.close()
