import logging
import socket
import threading
import time
from uuid import uuid4

import pytest
import redis

from kernel.config import get_settings
from kernel.events import Event, EventBus, encode_event
from kernel.events_redis import (
    RedisStreamConsumer,
    RedisStreamTransport,
    dead_letter_key,
    failure_count_key,
)
from kernel.testing import redis_available, temporary_stream

UNREACHABLE = "redis://127.0.0.1:1/0"
# Port 1 may refuse (ConnectionError) or drop packets (TimeoutError) depending on the host.
NO_REDIS = (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError)


def _skip_without_redis():
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")


def _group() -> str:
    return f"g-{uuid4().hex[:8]}-api"


def _event(name: str = "t.thing", **payload) -> Event:
    return Event(name, payload or {"k": "v"}, "test")


class _Silent:
    """A local TCP server that accepts connections and never replies."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.conns: list[socket.socket] = []
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._accept, daemon=True)

    def _accept(self):
        while not self._done.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                continue
            self.conns.append(conn)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._done.set()
        self._thread.join(2)
        for conn in self.conns:
            conn.close()
        self.sock.close()


# -- without Redis -----------------------------------------------------------------------------


def test_key_helpers():
    assert dead_letter_key("s") == "s:dead"
    assert failure_count_key("s") == "s:failures"


def test_send_to_unreachable_redis_raises_quickly():
    transport = RedisStreamTransport(UNREACHABLE, "s")
    started = time.monotonic()
    with pytest.raises(NO_REDIS):
        transport.send("{}")
    assert time.monotonic() - started < 5


def test_bus_publish_survives_unreachable_redis():
    bus = EventBus()
    bus.use_transport(RedisStreamTransport(UNREACHABLE, "s"))
    assert bus.publish(_event()) == 0


def test_consumer_on_unreachable_redis_keeps_running_and_stops(caplog):
    consumer = RedisStreamConsumer(UNREACHABLE, "s", "g", "c", EventBus())
    assert consumer.stop() is True  # never started
    with caplog.at_level(logging.WARNING):
        started = time.monotonic()
        consumer.start()
        assert time.monotonic() - started < 3
        time.sleep(0.5)
        assert consumer.running
        started = time.monotonic()
        assert consumer.stop(timeout=5) is True
        assert time.monotonic() - started < 5
    assert not consumer.running
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_unresponsive_server_respects_time_bounds():
    with _Silent() as server:
        url = f"redis://127.0.0.1:{server.port}/0"
        consumer = RedisStreamConsumer(url, "s", "g", "c", EventBus(), block_ms=1000)
        started = time.monotonic()
        consumer.start()
        assert time.monotonic() - started < 5
        started = time.monotonic()
        assert consumer.stop(timeout=5) is True
        assert time.monotonic() - started < 5
        assert not consumer.running

        transport = RedisStreamTransport(url, "s")
        started = time.monotonic()
        with pytest.raises(redis.exceptions.TimeoutError):
            transport.send("{}")
        assert time.monotonic() - started < 5

        bus = EventBus()
        bus.use_transport(transport)
        started = time.monotonic()
        assert bus.publish(_event()) == 0
        assert time.monotonic() - started < 5


# -- with Redis --------------------------------------------------------------------------------


def _consumer(url, stream, group, name="c1", **kwargs):
    seen: list[Event] = []
    bus = EventBus()
    bus.subscribe("*", seen.append)
    kwargs.setdefault("block_ms", 10)
    return RedisStreamConsumer(url, stream, group, name, bus, **kwargs), seen


def _pending(client, stream, group) -> int:
    return client.xpending(stream, group)["pending"]


@pytest.mark.redis
def test_round_trip_through_stream():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        group = _group()
        consumer, seen = _consumer(url, stream, group)
        consumer.ensure_group()
        event = _event("t.round", n=1, text="é")
        RedisStreamTransport(url, stream).send(encode_event(event))
        assert consumer.poll_once() == 1
        assert seen == [event]
        assert _pending(redis.Redis.from_url(url), stream, group) == 0


@pytest.mark.redis
def test_every_group_receives_every_event():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        first, seen_first = _consumer(url, stream, _group())
        second, seen_second = _consumer(url, stream, _group())
        first.ensure_group()
        second.ensure_group()
        event = _event()
        RedisStreamTransport(url, stream).send(encode_event(event))
        assert first.poll_once() == 1
        assert second.poll_once() == 1
        assert seen_first == seen_second == [event]


@pytest.mark.redis
def test_consumers_in_one_group_share_events():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        group = _group()
        one, seen_one = _consumer(url, stream, group, "c1", batch=3)
        two, seen_two = _consumer(url, stream, group, "c2", batch=3)
        one.ensure_group()
        transport = RedisStreamTransport(url, stream)
        events = [_event(n=i) for i in range(20)]
        for event in events:
            transport.send(encode_event(event))
        for _ in range(20):
            one.poll_once()
            two.poll_once()
        ids = [e.id for e in seen_one + seen_two]
        assert sorted(ids) == sorted(e.id for e in events)
        assert len(ids) == len(set(ids)) == 20
        assert seen_one and seen_two


@pytest.mark.redis
def test_group_sees_only_events_after_creation():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        transport = RedisStreamTransport(url, stream)
        before, after = _event(n=1), _event(n=2)
        transport.send(encode_event(before))
        consumer, seen = _consumer(url, stream, _group())
        consumer.ensure_group()
        transport.send(encode_event(after))
        assert consumer.poll_once() == 1
        assert seen == [after]


@pytest.mark.redis
def test_ensure_group_is_idempotent():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        group = _group()
        consumer, _ = _consumer(url, stream, group)
        consumer.ensure_group()
        consumer.ensure_group()
        groups = redis.Redis.from_url(url).xinfo_groups(stream)
        assert [g["name"] for g in groups] == [group.encode()]


@pytest.mark.redis
def test_missing_group_is_recreated():
    _skip_without_redis()
    url = get_settings().redis_url
    client = redis.Redis.from_url(url)
    with temporary_stream() as stream:
        group = _group()
        consumer, _ = _consumer(url, stream, group)
        consumer.ensure_group()
        client.delete(stream)
        assert consumer.poll_once() == 0
        assert [g["name"] for g in client.xinfo_groups(stream)] == [group.encode()]


@pytest.mark.redis
def test_started_consumer_delivers_and_stops():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        consumer, seen = _consumer(url, stream, _group(), block_ms=100)
        consumer.start()
        try:
            event = _event()
            RedisStreamTransport(url, stream).send(encode_event(event))
            deadline = time.monotonic() + 5
            while not seen and time.monotonic() < deadline:
                time.sleep(0.02)
            assert seen == [event]
        finally:
            started = time.monotonic()
            assert consumer.stop(timeout=5) is True
            assert time.monotonic() - started < 5
        assert not consumer.running
        assert consumer.stop() is True


@pytest.mark.redis
def test_stream_is_trimmed():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        transport = RedisStreamTransport(url, stream, maxlen=100)
        for i in range(1000):
            transport.send(encode_event(_event(n=i)))
        assert redis.Redis.from_url(url).xlen(stream) <= 300
