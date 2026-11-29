import json
import threading

from kernel.events import Event, EventBus, decode_event, encode_event
from kernel.telemetry import current_request_id, request_scope
from kernel.telemetry.testing import captured_telemetry, text_of_span

SENTINEL = "SENTINEL-7f3a"
RID = "a" * 32
TP = "00-" + "b" * 32 + "-" + "c" * 16 + "-01"


def test_envelope_unchanged_outside_any_request():
    bus, sent = EventBus(), []

    class T:
        def send(self, envelope):
            sent.append(envelope)

    bus.use_transport(T())
    bus.publish(Event("a.b", {"x": 1}, "test"))
    assert len(sent) == 1
    assert "trace" not in json.loads(sent[0])
    assert "trace" not in json.loads(encode_event(Event("a.b", {}, "test")))


def test_publish_inside_request_carries_trace():
    bus, sent = EventBus(), []

    class T:
        def send(self, envelope):
            sent.append(envelope)

    bus.use_transport(T())
    with captured_telemetry() as cap, request_scope() as rid:
        from kernel.telemetry.tracing import operation_span

        with operation_span("outer"):
            bus.publish(Event("a.b", {}, "test"))
        assert cap.spans()
    trace = json.loads(sent[0])["trace"]
    assert trace["afi_request_id"] == rid
    assert set(trace) <= {"afi_request_id", "traceparent"}
    assert "traceparent" in trace


def test_encode_decode_round_trip_keeps_carrier():
    carrier = {"afi_request_id": RID, "traceparent": TP}
    event = Event("a.b", {}, "test", trace=carrier)
    back = decode_event(encode_event(event))
    assert back.trace == carrier
    assert back == event


def test_malformed_trace_is_dropped_not_rejected():
    base = json.loads(encode_event(Event("a.b", {}, "test")))
    for bad in (SENTINEL, 7, [RID], {"afi_request_id": SENTINEL, "traceparent": SENTINEL, "x": SENTINEL},
                {"afi_request_id": RID.upper()}, None):
        base["trace"] = bad
        event = decode_event(json.dumps(base))
        assert event.trace == {}
        assert SENTINEL not in repr(event.trace)


def test_deliver_from_another_thread_restores_request_id():
    bus, seen = EventBus(), []
    bus.subscribe("a.b", lambda e: seen.append(current_request_id()))
    event = Event("a.b", {}, "test", trace={"afi_request_id": RID})
    t = threading.Thread(target=bus.deliver, args=(event,))
    t.start()
    t.join(10)
    assert seen == [RID]
    assert current_request_id() is None


def test_deliver_span_marks_error_when_a_handler_fails():
    bus = EventBus()

    def boom(_):
        raise RuntimeError(SENTINEL)

    bus.subscribe("a.b", boom)
    bus.subscribe("a.b", lambda e: None)
    with captured_telemetry() as cap:
        assert bus.deliver(Event("a.b", {}, "test")).failed == 1
        spans = cap.spans()
        assert spans
        span = spans[-1]
        assert span.name == "event deliver"
        assert span.attributes["afi.outcome"] == "error"
        assert span.attributes["afi.event"] == "a.b"
        assert SENTINEL not in text_of_span(span)


def test_unregistered_event_name_is_unknown():
    bus = EventBus()
    bus.subscribe("*", lambda e: None)
    bus.subscribe("a.b", lambda e: None)
    assert bus.registered_names() == frozenset({"a.b"})
    with captured_telemetry() as cap:
        bus.deliver(Event(SENTINEL, {}, "test"))
        spans = cap.spans()
        assert spans
        assert spans[-1].attributes["afi.event"] == "unknown"
        assert SENTINEL not in text_of_span(spans[-1])


def test_event_equality_ignores_trace():
    a = Event("a.b", {}, "test", id="1", at=Event("x", {}, "y").at)
    b = Event("a.b", {}, "test", id="1", at=a.at, trace={"afi_request_id": RID})
    assert a == b
