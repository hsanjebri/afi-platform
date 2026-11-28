from uuid import uuid4

import pytest
import redis

from kernel.config import get_settings
from kernel.events import Event, EventBus, encode_event
from kernel.events_redis import RedisStreamConsumer, RedisStreamTransport
from kernel.testing import redis_available, temporary_stream


def _skip_without_redis():
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")


def _group() -> str:
    return f"g-{uuid4().hex[:8]}-api"


def _event(**payload) -> Event:
    return Event("t.thing", payload or {"k": "v"}, "test")


def _consumer(url, stream, group, **kwargs):
    seen: list[Event] = []
    bus = EventBus()
    bus.subscribe("*", seen.append)
    kwargs.setdefault("block_ms", 10)
    return RedisStreamConsumer(url, stream, group, "c1", bus, **kwargs), seen


@pytest.mark.redis
def test_group_from_start_sees_earlier_events():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        transport = RedisStreamTransport(url, stream)
        first, second = _event(n=1), _event(n=2)
        transport.send(encode_event(first))
        consumer, seen = _consumer(url, stream, _group(), start_id="0")
        consumer.ensure_group()
        transport.send(encode_event(second))
        assert consumer.poll_once() == 2
        assert seen == [first, second]


@pytest.mark.redis
def test_default_start_id_still_skips_earlier_events():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        transport = RedisStreamTransport(url, stream)
        first, second = _event(n=1), _event(n=2)
        transport.send(encode_event(first))
        consumer, seen = _consumer(url, stream, _group())
        consumer.ensure_group()
        transport.send(encode_event(second))
        assert consumer.poll_once() == 1
        assert seen == [second]


@pytest.mark.redis
def test_group_from_start_is_created_once():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        group = _group()
        transport = RedisStreamTransport(url, stream)
        transport.send(encode_event(_event(n=1)))
        consumer, seen = _consumer(url, stream, group, start_id="0")
        consumer.ensure_group()
        assert consumer.poll_once() == 1
        consumer.ensure_group()
        assert consumer.poll_once() == 0
        assert len(seen) == 1
        groups = redis.Redis.from_url(url).xinfo_groups(stream)
        assert [g["name"] for g in groups] == [group.encode()] or [g["name"] for g in groups] == [group]


@pytest.mark.parametrize("bad", ["1-0", "", ">", "+", 0])
def test_invalid_start_id_is_refused(bad):
    with pytest.raises(ValueError):
        RedisStreamConsumer("redis://127.0.0.1:1/0", "s", "g", "c", EventBus(), start_id=bad)
