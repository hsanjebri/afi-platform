"""At-least-once delivery, recovery, reclaim and dead-letter rules against a live Redis."""
import logging
import time
from uuid import uuid4

import pytest
import redis

from kernel.config import get_settings
from kernel.events import Event, EventBus, encode_event
from kernel.events_redis import RedisStreamConsumer, dead_letter_key, failure_count_key
from kernel.testing import redis_available, temporary_stream

pytestmark = pytest.mark.redis

PAST_IDLE = 0.15  # seconds; every reclaim test uses min_idle_ms=100 unless stated


def _skip_without_redis():
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")


class _Interrupt(BaseException):
    """Stands in for KeyboardInterrupt / SystemExit: `deliver` does not catch it."""


class _Rig:
    def __init__(self, stream: str):
        self.url = get_settings().redis_url
        self.stream = stream
        self.group = f"g-{uuid4().hex[:8]}-api"
        self.client = redis.Redis.from_url(self.url)
        self.failures = failure_count_key(stream)
        self.dead = dead_letter_key(stream)
        self.consumers: list[RedisStreamConsumer] = []

    def consumer(self, name="c1", handlers=None, **kwargs) -> RedisStreamConsumer:
        bus = EventBus()
        for event_name, handler in (handlers or {}).items():
            bus.subscribe(event_name, handler)
        kwargs.setdefault("block_ms", 10)
        kwargs.setdefault("min_idle_ms", 100)
        kwargs.setdefault("max_attempts", 3)
        consumer = RedisStreamConsumer(self.url, self.stream, self.group, name, bus, **kwargs)
        consumer.ensure_group()
        return consumer

    def send(self, name="t.thing", **payload) -> Event:
        event = Event(name, payload or {"k": "v"}, "test")
        self.client.xadd(self.stream, {"event": encode_event(event)})
        return event

    def raw_add(self, value: str) -> bytes:
        return self.client.xadd(self.stream, {"event": value})

    def raw_read(self, consumer: str, count: int = 100):
        reply = self.client.xreadgroup(self.group, consumer, {self.stream: ">"}, count=count)
        return [entry for _stream, entries in reply for entry in entries]

    def pending(self) -> int:
        return self.client.xpending(self.stream, self.group)["pending"]

    def pending_ids(self) -> list[bytes]:
        rows = self.client.xpending_range(self.stream, self.group, "-", "+", 1000)
        return [row["message_id"] for row in rows]

    def failure_fields(self) -> list[bytes]:
        return self.client.hkeys(self.failures)

    def dead_entries(self):
        return self.client.xrange(self.dead)


@pytest.fixture
def rig():
    _skip_without_redis()
    with temporary_stream() as stream:
        yield _Rig(stream)


def _drain(consumer, rig, rounds=10):
    """Poll past the idle threshold until nothing is pending (bounded)."""
    for _ in range(rounds):
        consumer.poll_once()
        if rig.pending() == 0:
            return
        time.sleep(PAST_IDLE)
    raise AssertionError("entries still pending")


def test_failing_handler_leaves_entry_pending_and_it_is_redelivered(rig):
    calls: list[str] = []

    def flaky(event):
        calls.append(event.id)
        if len(calls) == 1:
            raise ValueError("boom")

    consumer = rig.consumer(handlers={"t.thing": flaky})
    event = rig.send()
    assert consumer.poll_once() == 0
    (entry_id,) = rig.pending_ids()
    assert rig.failure_fields() == [f"{rig.group}:{entry_id.decode()}".encode()]
    assert rig.client.hget(rig.failures, f"{rig.group}:{entry_id.decode()}") == b"1"

    time.sleep(PAST_IDLE)
    assert consumer.poll_once() == 1
    assert calls == [event.id, event.id]
    assert rig.pending() == 0
    assert rig.failure_fields() == []


def test_interrupted_recovery_never_dead_letters_an_untouched_entry(rig):
    rig.consumer("setup")
    rig.send("t.a")
    rig.send("t.b")
    entries = rig.raw_read("c1")
    assert len(entries) == 2
    id_b = entries[1][0]

    def interrupt(event):
        raise _Interrupt

    for _ in range(7):
        b_calls: list[str] = []
        consumer = rig.consumer(
            "c1", {"t.a": interrupt, "t.b": lambda e: b_calls.append(e.id)}, max_attempts=3
        )
        with pytest.raises(_Interrupt):
            consumer.recover()
        assert b_calls == []
        assert id_b in rig.pending_ids()
        assert rig.dead_entries() == []
        assert rig.failure_fields() == []
    # Redis's own counter grew past the limit meanwhile and must not matter.
    rows = rig.client.xpending_range(rig.stream, rig.group, "-", "+", 10)
    assert all(row["times_delivered"] > 3 for row in rows)

    seen: list[str] = []
    consumer = rig.consumer("c1", {"t.a": lambda e: seen.append("a"), "t.b": lambda e: seen.append("b")})
    assert consumer.recover() == 2
    assert seen == ["a", "b"]
    assert rig.pending() == 0
    assert rig.dead_entries() == []


def test_failure_count_write_failure_keeps_entry_pending(rig, caplog):
    rig.client.set(rig.failures, "not a hash")
    calls: list[str] = []

    def always(event):
        calls.append(event.id)
        raise ValueError("boom")

    consumer = rig.consumer(handlers={"t.thing": always})
    rig.send()
    with caplog.at_level(logging.WARNING):
        for i in range(5):
            if i:
                time.sleep(PAST_IDLE)
            consumer.poll_once()
    (entry_id,) = rig.pending_ids()
    assert len(calls) == 5
    assert any(r.levelno == logging.ERROR and entry_id.decode() in r.getMessage() for r in caplog.records)
    assert rig.dead_entries() == []

    rig.client.delete(rig.failures)
    for _ in range(3):
        time.sleep(PAST_IDLE)
        consumer.poll_once()
    assert len(rig.dead_entries()) == 1
    assert rig.pending() == 0


def test_entry_of_stopped_consumer_is_reclaimed_on_next_start(rig):
    setup = rig.consumer("setup")
    rig.send()
    assert len(rig.raw_read("c1")) == 1
    seen: list[Event] = []
    consumer = rig.consumer("c1", {"*": seen.append}, min_idle_ms=60_000, block_ms=100)
    consumer.start()
    try:
        deadline = time.monotonic() + 5
        while not seen and time.monotonic() < deadline:
            time.sleep(0.02)
        assert len(seen) == 1
    finally:
        assert consumer.stop(timeout=5) is True
    assert rig.pending() == 0
    assert setup.stop() is True


def test_idle_entry_of_dead_consumer_is_reclaimed_after_threshold(rig):
    seen: list[Event] = []
    consumer = rig.consumer("c2", {"*": seen.append})
    rig.send()
    assert len(rig.raw_read("dead-1")) == 1
    assert consumer.poll_once() == 0
    assert seen == []
    time.sleep(PAST_IDLE)
    assert consumer.poll_once() == 1
    assert len(seen) == 1
    assert rig.pending() == 0


def test_reclaim_scans_past_a_long_ineligible_prefix(rig):
    seen: list[str] = []
    consumer = rig.consumer(
        "c2", {"*": lambda e: seen.append(e.name)}, batch=2, min_idle_ms=500, block_ms=10
    )
    for _ in range(40):
        rig.send("t.prefix")
    rig.send("t.orphan")
    entries = rig.raw_read("dead-1", 100)
    assert len(entries) == 41
    time.sleep(0.6)
    rig.client.xclaim(rig.stream, rig.group, "dead-2", 0, [e[0] for e in entries[:40]])
    for _ in range(5):
        consumer.poll_once()
        if "t.orphan" in seen:
            break
    assert seen == ["t.orphan"]
    assert rig.pending() == 40


def test_recover_makes_one_pass_when_dead_letter_write_fails(rig):
    rig.client.set(rig.dead, "not a stream")
    calls: list[str] = []
    first = rig.consumer("c1", {"*": calls.append})
    rig.raw_add("not json")
    assert len(rig.raw_read("c1")) == 1
    started = time.monotonic()
    assert first.recover() == 0
    assert time.monotonic() - started < 2
    assert rig.pending() == 1
    assert calls == []

    second = rig.consumer("c1", {"*": calls.append}, block_ms=100)
    started = time.monotonic()
    second.start()
    assert time.monotonic() - started < 3
    started = time.monotonic()
    assert second.stop(timeout=5) is True
    assert time.monotonic() - started < 5
    assert rig.pending() == 1
    assert calls == []


def test_poison_handler_entry_goes_to_dead_letter_after_max_attempts(rig):
    calls: list[str] = []

    def always(event):
        calls.append(event.id)
        raise ValueError("boom")

    consumer = rig.consumer(handlers={"t.thing": always}, max_attempts=3)
    event = rig.send()
    consumer.poll_once()
    (original,) = rig.pending_ids()
    for _ in range(10):
        if rig.pending() == 0:
            break
        time.sleep(PAST_IDLE)
        consumer.poll_once()
    assert calls == [event.id] * 3
    assert rig.failure_fields() == []
    assert rig.pending() == 0
    ((_, fields),) = rig.dead_entries()
    assert b"3 times" in fields[b"reason"]
    assert fields[b"entry"] == original
    assert fields[b"group"] == rig.group.encode()
    assert fields[b"consumer"] == b"c1"
    assert fields[b"event"] == encode_event(event).encode()
    assert fields[b"at"]
    time.sleep(PAST_IDLE)
    consumer.poll_once()
    assert len(calls) == 3


def test_undecodable_entry_goes_to_dead_letter(rig):
    calls: list[Event] = []
    consumer = rig.consumer(handlers={"*": calls.append})
    rig.raw_add("not json")
    assert consumer.poll_once() == 0
    assert calls == []
    ((_, fields),) = rig.dead_entries()
    assert fields[b"reason"].startswith(b"undecodable")
    assert fields[b"event"] == b"not json"
    assert rig.pending() == 0


def test_healthy_entries_after_poison_are_handled(rig):
    ok: list[str] = []

    def always(event):
        raise ValueError("boom")

    consumer = rig.consumer(handlers={"t.poison": always, "t.ok": lambda e: ok.append(e.id)})
    rig.raw_add("not json")
    rig.send("t.poison")
    first, second = rig.send("t.ok"), rig.send("t.ok")
    assert consumer.poll_once() == 2
    assert ok == [first.id, second.id]
    assert rig.pending() == 1  # only the failing one, counted and waiting


def test_repeated_id_reaches_handler_twice(rig):
    seen: list[str] = []
    consumer = rig.consumer(handlers={"*": lambda e: seen.append(e.id)})
    envelope = encode_event(Event("t.thing", {"k": "v"}, "test"))
    rig.client.xadd(rig.stream, {"event": envelope})
    rig.client.xadd(rig.stream, {"event": envelope})
    assert consumer.poll_once() == 2
    assert len(seen) == 2 and seen[0] == seen[1]
    assert rig.pending() == 0


def test_dead_letter_write_failure_keeps_entry_pending(rig, caplog):
    rig.client.set(rig.dead, "not a stream")
    consumer = rig.consumer()
    entry_id = rig.raw_add("not json")
    with caplog.at_level(logging.WARNING):
        assert consumer.poll_once() == 0
    assert rig.pending_ids() == [entry_id]
    assert any(r.levelno == logging.ERROR and entry_id.decode() in r.getMessage() for r in caplog.records)


def test_recover_reports_entry_removed_before_acknowledgement(rig, caplog):
    calls: list[Event] = []
    consumer = rig.consumer("c1", {"*": calls.append})
    rig.send()
    ((entry_id, _),) = rig.raw_read("c1")
    rig.client.xdel(rig.stream, entry_id)
    with caplog.at_level(logging.WARNING):
        assert consumer.recover() == 0
    assert any(r.levelno == logging.WARNING and entry_id.decode() in r.getMessage() for r in caplog.records)
    assert calls == []
    assert rig.pending() == 0


def test_entry_removed_before_acknowledgement_is_logged(rig, caplog):
    calls: list[Event] = []
    consumer = rig.consumer("c2", {"*": calls.append})
    rig.send()
    ((entry_id, _),) = rig.raw_read("dead-1")
    rig.client.xdel(rig.stream, entry_id)
    time.sleep(PAST_IDLE)
    with caplog.at_level(logging.WARNING):
        consumer.poll_once()
    assert any(r.levelno == logging.WARNING and entry_id.decode() in r.getMessage() for r in caplog.records)
    assert calls == []
    assert rig.pending() == 0


def test_reclaim_of_deleted_entry_drops_its_failure_count(rig, caplog):
    def failing(event):
        raise ValueError("boom")

    first = rig.consumer("c1", {"t.thing": failing})
    rig.send()
    assert first.poll_once() == 0
    (entry_id,) = rig.pending_ids()
    assert rig.failure_fields() == [f"{rig.group}:{entry_id.decode()}".encode()]
    rig.client.xdel(rig.stream, entry_id)
    time.sleep(PAST_IDLE)
    second = rig.consumer("c2", {"*": lambda e: None})
    with caplog.at_level(logging.WARNING):
        assert second.poll_once() == 0
    assert any(r.levelno == logging.WARNING and entry_id.decode() in r.getMessage() for r in caplog.records)
    assert rig.pending() == 0
    assert rig.failure_fields() == []
    assert rig.dead_entries() == []


def test_stop_requested_mid_batch_leaves_the_rest_untouched(rig):
    handled: list[str] = []
    holder: dict = {}

    def first_asks_to_stop(event):
        handled.append(event.id)
        holder["consumer"].stop()  # no thread yet: only sets the stop flag

    first_consumer = rig.consumer("c1", {"t.thing": first_asks_to_stop})
    holder["consumer"] = first_consumer
    events = [rig.send(n=i) for i in range(3)]
    assert first_consumer.poll_once() == 1
    assert handled == [events[0].id]
    remaining = rig.pending_ids()
    assert len(remaining) == 2
    assert rig.failure_fields() == []
    assert rig.dead_entries() == []

    later: list[str] = []
    second = rig.consumer("c2", {"t.thing": lambda e: later.append(e.id)})
    time.sleep(PAST_IDLE)
    assert second.poll_once() == 2
    assert later == [events[1].id, events[2].id]
    assert rig.pending() == 0
    assert rig.failure_fields() == []


def test_recover_skips_entry_acknowledged_elsewhere(rig, caplog):
    calls: list[Event] = []
    consumer = rig.consumer("c1", {"*": calls.append})
    rig.send()
    ((entry_id, _),) = rig.raw_read("c1")
    rig.client.xclaim(rig.stream, rig.group, "c2", 0, [entry_id])
    rig.client.xack(rig.stream, rig.group, entry_id)
    with caplog.at_level(logging.DEBUG):
        assert consumer.recover() == 0
    assert calls == []
    assert not any("lost" in r.getMessage() for r in caplog.records)
    assert rig.dead_entries() == []
    assert rig.failure_fields() == []


def test_failure_not_counted_for_entry_taken_over(rig):
    def overtaken(event):
        (entry_id,) = rig.pending_ids()
        rig.client.xclaim(rig.stream, rig.group, "c2", 0, [entry_id])
        rig.client.xack(rig.stream, rig.group, entry_id)
        raise ValueError("boom")

    consumer = rig.consumer("c1", {"t.thing": overtaken})
    rig.send()
    assert consumer.poll_once() == 0
    assert rig.failure_fields() == []
    assert rig.dead_entries() == []
    assert rig.pending() == 0


def test_count_hash_holds_only_pending_entries(rig):
    state = {"flaky": 0}

    def flaky(event):
        state["flaky"] += 1
        if state["flaky"] == 1:
            raise ValueError("boom")

    def poison(event):
        raise ValueError("boom")

    consumer = rig.consumer(
        "c1", {"t.ok": lambda e: None, "t.flaky": flaky, "t.poison": poison}, max_attempts=2
    )
    rig.send("t.gone")
    ((gone_id, _),) = rig.raw_read("dead-1", 1)
    rig.client.xdel(rig.stream, gone_id)
    rig.send("t.ok")
    rig.send("t.flaky")
    rig.send("t.poison")
    rig.raw_add("not json")
    _drain(consumer, rig)
    assert rig.pending() == 0
    assert rig.client.hlen(rig.failures) == 0
    assert len(rig.dead_entries()) == 2  # poison and undecodable


def test_consumer_logs_have_no_payload(rig, caplog):
    marker = "SYNTH-MARKER-9f3a"

    class Handler:
        def __repr__(self):
            return f"Handler({marker})"

        def __call__(self, event):
            raise ValueError(event.payload["note"])

    consumer = rig.consumer(handlers={"t.thing": Handler()}, max_attempts=2)
    with caplog.at_level(logging.DEBUG):
        rig.raw_add(f"not json {marker}")
        rig.send("t.thing", note=marker)
        _drain(consumer, rig)
    assert caplog.records
    assert marker not in caplog.text
    assert len(rig.dead_entries()) == 2
