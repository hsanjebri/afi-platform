import json
import logging
from datetime import UTC, datetime, timedelta, timezone

import pytest

from kernel.events import (
    Delivery,
    Event,
    EventBus,
    EventDecodeError,
    decode_event,
    encode_event,
)

MARKER = "synthetic-marker-7f3a"


def test_round_trip_preserves_every_field():
    at = datetime(2026, 3, 4, 10, 30, 5, 123456, tzinfo=timezone(timedelta(hours=1)))
    payload = {
        "nested": {"a": [1, 2, {"b": None}]},
        "flag": True,
        "n": 7,
        "x": 2.5,
        "none": None,
        "ar": "مرحبا بالعالم",
    }
    event = Event("mod.fact", payload, "mod", at=at, id="abc123")
    back = decode_event(encode_event(event))
    assert back == event
    assert back.at.utcoffset() == timedelta(hours=1)


def test_events_get_distinct_ids():
    a, b = Event("a", {}, "t"), Event("a", {}, "t")
    assert a.id and b.id and a.id != b.id


def test_positional_construction_still_works():
    event = Event("a", {"k": 1}, "t")
    assert (event.name, event.payload, event.source) == ("a", {"k": 1}, "t")
    assert event.at.tzinfo is not None


@pytest.mark.parametrize(
    "payload, error",
    [
        ({"d": datetime(2026, 1, 1, tzinfo=UTC)}, TypeError),
        ({"s": {1, 2}}, TypeError),
        ({"f": float("nan")}, ValueError),
        ({"f": float("inf")}, ValueError),
    ],
)
def test_encode_rejects_non_json_payload(payload, error):
    with pytest.raises(error):
        encode_event(Event("a", payload, "t"))


def test_encode_rejects_naive_at():
    with pytest.raises(ValueError):
        encode_event(Event("a", {}, "t", at=datetime(2026, 1, 1)))


def _envelope(**changes):
    base = {
        "v": 1,
        "id": "i1",
        "name": "a.b",
        "source": "t",
        "at": "2026-01-01T00:00:00+00:00",
        "payload": {"secret": MARKER},
    }
    for key, value in changes.items():
        if value is ...:
            del base[key]
        else:
            base[key] = value
    return json.dumps(base)


@pytest.mark.parametrize(
    "data",
    [
        '{"payload": {"secret": "' + MARKER + '"',
        json.dumps([MARKER]),
        _envelope(v=...),
        _envelope(v=2),
        _envelope(name=...),
        _envelope(name=""),
        _envelope(payload=[MARKER]),
        _envelope(at="not-a-date-" + MARKER),
        _envelope(at="2026-01-01T00:00:00"),
        _envelope(id=5),
        _envelope(id=""),
    ],
)
def test_decode_rejects(data):
    with pytest.raises(EventDecodeError) as info:
        decode_event(data)
    assert MARKER not in str(info.value)


def test_decode_accepts_bytes():
    event = Event("a", {"ar": "نص"}, "t")
    assert decode_event(encode_event(event).encode("utf-8")) == event


def test_publish_rejects_bad_payload_before_delivery():
    bus, seen = EventBus(), []
    bus.subscribe("a", seen.append)
    with pytest.raises(TypeError):
        bus.publish(Event("a", {"s": {1}}, "t"))
    assert seen == []


def test_deliver_counts_ok_and_failed():
    bus, order = EventBus(), []

    def boom(_):
        raise RuntimeError("x")

    bus.subscribe("*", lambda e: order.append("any"))
    bus.subscribe("a", lambda e: order.append("exact"))
    bus.subscribe("a", boom)
    event = Event("a", {}, "t")
    assert bus.deliver(event) == Delivery(ok=2, failed=1)
    assert order == ["exact", "any"]
    assert bus.dispatch(event) == 2
    assert EventBus().deliver(event) == Delivery(0, 0)


class _Interrupt(BaseException):
    pass


def test_deliver_lets_base_exceptions_through():
    bus = EventBus()

    def stop(_):
        raise _Interrupt

    bus.subscribe("a", stop)
    with pytest.raises(_Interrupt):
        bus.deliver(Event("a", {}, "t"))


def test_handler_failure_log_has_no_payload(caplog):
    bus = EventBus()

    def leaky_handler(event):
        raise ValueError(event.payload["note"])

    bus.subscribe("a", leaky_handler)
    event = Event("a", {"note": MARKER}, "t")
    with caplog.at_level(logging.INFO):
        assert bus.deliver(event) == Delivery(0, 1)
    assert caplog.records
    for needle in (event.name, event.id, "leaky_handler", "ValueError"):
        assert needle in caplog.text
    assert MARKER not in caplog.text
    for record in caplog.records:
        assert record.exc_text is None
        assert MARKER not in record.getMessage()


class _Recorder:
    def __init__(self):
        self.sent = []

    def send(self, envelope):
        self.sent.append(envelope)


def test_publish_with_transport_sends_envelope_and_runs_no_handler():
    bus, seen, transport = EventBus(), [], _Recorder()
    bus.subscribe("a", seen.append)
    bus.use_transport(transport)
    assert bus.transport is transport
    event = Event("a", {"k": 1}, "t")
    assert bus.publish(event) == 0
    assert transport.sent == [encode_event(event)]
    assert seen == []


def test_failing_transport_is_logged_not_raised(caplog):
    class Broken:
        def send(self, envelope):
            raise RuntimeError(MARKER)

    bus = EventBus()
    bus.use_transport(Broken())
    event = Event("a", {"note": MARKER + "-payload"}, "t")
    with caplog.at_level(logging.INFO):
        assert bus.publish(event) == 0
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert errors
    text = " ".join(r.getMessage() for r in errors)
    assert event.name in text and event.id in text
    assert MARKER not in caplog.text
    assert all(r.exc_text is None for r in caplog.records)


def test_detaching_transport_restores_local_delivery():
    bus, seen, transport = EventBus(), [], _Recorder()
    bus.subscribe("a", seen.append)
    bus.use_transport(transport)
    bus.publish(Event("a", {}, "t"))
    assert seen == []
    bus.use_transport(None)
    assert bus.transport is None
    assert bus.publish(Event("a", {}, "t")) == 1
    assert len(seen) == 1 and len(transport.sent) == 1
