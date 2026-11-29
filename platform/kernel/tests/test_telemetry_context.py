"""Request id and trace carrier: minted on the server, validated wherever one is carried."""
import threading

import pytest
from opentelemetry import baggage
from opentelemetry import context as otel_context
from opentelemetry.sdk.trace import TracerProvider

from kernel.telemetry import (
    MINTED_ID_PATTERN,
    capture,
    clean_carrier,
    current_ids,
    current_request_id,
    new_request_id,
    request_scope,
    restored,
)

VALID_ID = "0123456789abcdef0123456789abcdef"
TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
SPAN_ID = "00f067aa0ba902b7"
VALID_TRACEPARENT = f"00-{TRACE_ID}-{SPAN_ID}-01"
SENTINEL = "SENTINEL-request-0001"

_tracer = TracerProvider().get_tracer("test_telemetry_context")


def test_request_scope_mints_and_resets():
    assert current_request_id() is None
    with request_scope() as first:
        assert MINTED_ID_PATTERN.match(first)
        assert current_request_id() == first
        with request_scope() as inner:
            assert inner != first
            assert current_request_id() == inner
        assert current_request_id() == first
    assert current_request_id() is None
    with pytest.raises(RuntimeError):
        with request_scope():
            raise RuntimeError("boom")
    assert current_request_id() is None
    with pytest.raises(TypeError):
        request_scope(VALID_ID)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "carried",
    [
        VALID_ID[:31],
        VALID_ID + "a",
        VALID_ID.upper(),
        SENTINEL,
        VALID_ID[:30] + "\r\n",
        VALID_ID[:31] + "\n",
        VALID_ID + "\n",
        "",
        None,
        123,
        b"0123456789abcdef0123456789abcdef",
        [VALID_ID],
    ],
)
def test_carried_request_id_boundaries(carried):
    with restored({"afi_request_id": carried}) as request_id:
        assert request_id != carried
        assert MINTED_ID_PATTERN.match(request_id)
        assert current_request_id() == request_id
    assert current_request_id() is None
    assert "afi_request_id" not in clean_carrier({"afi_request_id": carried})


def test_carried_valid_request_id_is_kept():
    with restored({"afi_request_id": VALID_ID}) as request_id:
        assert request_id == VALID_ID
        assert current_request_id() == VALID_ID
    assert clean_carrier({"afi_request_id": VALID_ID}) == {"afi_request_id": VALID_ID}
    for hostile in (None, "text", 5, [VALID_ID], (VALID_ID,)):
        assert clean_carrier(hostile) == {}
        with restored(hostile) as request_id:
            assert MINTED_ID_PATTERN.match(request_id)


def test_traceparent_validation():
    good = clean_carrier({"traceparent": VALID_TRACEPARENT})
    assert good == {"traceparent": VALID_TRACEPARENT}
    bad = [
        f"00-{TRACE_ID.upper()}-{SPAN_ID}-01",
        f"00-{TRACE_ID[:31]}-{SPAN_ID}-01",
        f"00-{TRACE_ID}-{SPAN_ID[:15]}-01",
        f"00-{TRACE_ID}-{SPAN_ID}-1",
        f"01-{TRACE_ID}-{SPAN_ID}-01",
        f"00-{'0' * 32}-{SPAN_ID}-01",
        f"00-{TRACE_ID}-{'0' * 16}-01",
        f"00-{TRACE_ID}-{SPAN_ID}-01\n",
        f"00-{TRACE_ID}-{SPAN_ID}-01-extra",
        f"00-{TRACE_ID}-{SPAN_ID}-0g",
        SENTINEL,
        "",
        None,
        7,
    ]
    for value in bad:
        assert clean_carrier({"traceparent": value}) == {}, value
        with restored({"traceparent": value}):
            assert current_ids() == (None, None)
    with restored({"traceparent": VALID_TRACEPARENT}):
        assert current_ids()[0] == TRACE_ID
    # unknown keys are dropped
    assert clean_carrier({"traceparent": VALID_TRACEPARENT, "tracestate": "a=b", "x": SENTINEL}) == good


def test_capture_restore_round_trip_across_threads():
    assert capture() == {}
    with request_scope() as request_id, _tracer.start_as_current_span("outer"):
        trace_id, span_id = current_ids()
        carrier = capture()
    assert set(carrier) == {"afi_request_id", "traceparent"}
    assert carrier["afi_request_id"] == request_id
    assert carrier["traceparent"].split("-")[1] == trace_id
    assert carrier["traceparent"].split("-")[2] == span_id

    seen: dict[str, object] = {}

    def work() -> None:
        seen["before"] = (current_request_id(), current_ids())
        with restored(carrier) as carried:
            seen["inside"] = (carried, current_request_id(), current_ids()[0])
        seen["after"] = (current_request_id(), current_ids())

    thread = threading.Thread(target=work)
    thread.start()
    thread.join(timeout=30)
    assert not thread.is_alive()
    assert seen["before"] == (None, (None, None))
    assert seen["inside"] == (request_id, request_id, trace_id)
    assert seen["after"] == (None, (None, None))


def test_capture_never_carries_baggage():
    token = otel_context.attach(baggage.set_baggage("user", SENTINEL))
    try:
        with request_scope(), _tracer.start_as_current_span("outer"):
            carrier = capture()
            assert baggage.get_baggage("user") == SENTINEL
    finally:
        otel_context.detach(token)
    assert set(carrier) <= {"afi_request_id", "traceparent"}
    assert SENTINEL not in repr(carrier)
    assert "baggage" not in carrier
    # an incoming baggage key is dropped and not attached on restore
    with restored({**carrier, "baggage": f"user={SENTINEL}"}):
        assert baggage.get_baggage("user") is None
        assert baggage.get_all() == {}
    assert new_request_id() != new_request_id()
