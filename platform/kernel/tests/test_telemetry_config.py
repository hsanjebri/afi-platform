import asyncio
import io
import json
import logging
import time

import pytest
from opentelemetry import metrics, trace
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF, ParentBased
from opentelemetry.trace import SpanKind, StatusCode
from pydantic import ValidationError

from kernel import telemetry
from kernel.config import Settings
from kernel.telemetry import tracing
from kernel.telemetry.testing import captured_telemetry, preserved_logging, text_of_span

SENTINEL = "SENTINEL-7f3a-span-text"


def _settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def _is_always_off(state) -> bool:
    sampler = state.tracer_provider.sampler
    return isinstance(sampler, ParentBased) and sampler._root is ALWAYS_OFF


def test_defaults_attach_no_exporter():
    previous = tracing.get_state()
    initial = tracing._build_state(None, None, None, "none", "none")
    assert (initial.span_processor, initial.metric_reader) == (None, None)
    assert _is_always_off(initial)
    settings = _settings()
    assert (settings.telemetry_traces, settings.telemetry_metrics, settings.log_level) == ("none", "none", "INFO")
    with preserved_logging():
        try:
            telemetry.configure_telemetry("test", settings=settings)
            state = tracing.get_state()
            assert state.service == "test"
            assert state.span_processor is None
            assert state.metric_reader is None
            assert _is_always_off(state)
        finally:
            tracing._install(previous, shut_previous=False)


@pytest.mark.parametrize("name", ["AFI_LOG_LEVEL", "AFI_TELEMETRY_TRACES", "AFI_TELEMETRY_METRICS"])
def test_invalid_setting_fails(monkeypatch, name):
    monkeypatch.setenv(name, "bogus")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_configure_never_sets_global_providers():
    tracer_before = trace.get_tracer_provider()
    meter_before = metrics.get_meter_provider()
    with captured_telemetry():
        assert trace.get_tracer_provider() is tracer_before
        assert metrics.get_meter_provider() is meter_before
        assert tracing.get_state().tracer_provider is not tracer_before
    assert trace.get_tracer_provider() is tracer_before
    assert metrics.get_meter_provider() is meter_before


def test_operation_span_drops_unlisted_attributes():
    with captured_telemetry() as cap:
        with telemetry.operation_span(
            "proc_or.tender_risk", kind=SpanKind.INTERNAL,
            attributes={"afi.module": "proc_or", "prompt": SENTINEL, "url.query": SENTINEL},
        ) as span:
            span.set("afi.operation", "tender_risk")
            span.set("db.statement", SENTINEL)
            span.set("afi.request_id", {"not": "a scalar"})
        spans = cap.spans()
    assert len(spans) == 1
    assert dict(spans[0].attributes) == {
        "afi.module": "proc_or", "afi.operation": "tender_risk", "afi.outcome": "ok",
    }


def test_operation_span_error_records_class_only():
    with captured_telemetry() as cap:
        raised = ValueError(SENTINEL)
        with pytest.raises(ValueError) as caught:
            with telemetry.operation_span("modules.x", attributes={"afi.module": "x"}):
                raise raised
        spans = cap.spans()
    assert caught.value is raised
    assert len(spans) == 1
    span = spans[0]
    assert span.events == ()
    assert span.status.status_code == StatusCode.ERROR
    assert not span.status.description
    assert span.attributes["error.type"] == "ValueError"
    assert span.attributes["afi.outcome"] == "error"
    assert SENTINEL not in text_of_span(span)


def test_stop_iteration_and_generator_exit_are_not_errors():
    with captured_telemetry() as cap:
        for exc in (StopIteration(SENTINEL), StopAsyncIteration(SENTINEL), GeneratorExit(SENTINEL)):
            with pytest.raises(type(exc)):
                with telemetry.operation_span("kernel.stop"):
                    raise exc
        spans = cap.spans()
    assert len(spans) == 3
    for span in spans:
        assert span.attributes["afi.outcome"] == "ok"
        assert "error.type" not in span.attributes
        assert span.status.status_code != StatusCode.ERROR
        assert SENTINEL not in text_of_span(span)


def test_cancelled_outcome():
    with captured_telemetry() as cap:
        for exc in (asyncio.CancelledError(SENTINEL), KeyboardInterrupt(SENTINEL)):
            with pytest.raises(type(exc)):
                with telemetry.operation_span("kernel.cancel"):
                    raise exc
        spans = cap.spans()
    assert len(spans) == 2
    for span in spans:
        assert span.attributes["afi.outcome"] == "cancelled"
        assert span.status.status_code != StatusCode.ERROR
        assert SENTINEL not in text_of_span(span)
    assert [s.attributes["error.type"] for s in spans] == ["CancelledError", "KeyboardInterrupt"]


def test_explicit_error_outcome_not_overwritten():
    with captured_telemetry() as cap:
        with telemetry.operation_span("kernel.sticky") as span:
            span.set_outcome("error")
        with telemetry.operation_span("kernel.explicit_ok") as span:
            span.set_outcome("ok")
        with pytest.raises(RuntimeError):
            with telemetry.operation_span("kernel.ok_then_raise") as span:
                span.set_outcome("ok")
                raise RuntimeError(SENTINEL)
        spans = {s.name: s for s in cap.spans()}
    assert spans["kernel.sticky"].attributes["afi.outcome"] == "error"
    assert spans["kernel.sticky"].status.status_code == StatusCode.ERROR
    assert not spans["kernel.sticky"].status.description
    assert spans["kernel.explicit_ok"].attributes["afi.outcome"] == "ok"
    assert spans["kernel.ok_then_raise"].attributes["afi.outcome"] == "error"


def test_record_measure_bounds_values():
    with captured_telemetry() as cap:
        telemetry.record_measure("http", 12.0, {
            "http.request.method": "PROPFIND", "http.route": "/tenders/{n}",
            "http.response.status_code": 200, "url.query": SENTINEL, "afi.request_id": SENTINEL,
        })
        telemetry.record_measure("contract", 3.0, {
            "afi.module": "Bad Name!", "afi.operation": "tender_risk", "afi.outcome": SENTINEL,
            "prompt": SENTINEL,
        })
        telemetry.record_measure("task", 1.0, {"afi.task": SENTINEL + " x", "afi.outcome": "ok"})
        telemetry.record_measure("nonsense", 1.0, {"afi.module": "x"})
        points = cap.points()
    assert points
    by_name = {}
    for name, attrs, _ in points:
        by_name.setdefault(name, []).append(attrs)
    assert by_name["afi.http.server.requests"] == [{
        "http.request.method": "OTHER", "http.route": "/tenders/{n}", "http.response.status_code": 200,
    }]
    assert by_name["afi.contract.calls"] == [{
        "afi.module": "invalid", "afi.operation": "tender_risk", "afi.outcome": "invalid",
    }]
    assert by_name["afi.task.runs"] == [{"afi.task": "unregistered", "afi.outcome": "ok"}]
    assert all(SENTINEL not in json.dumps(a) for attrs in by_name.values() for a in attrs)
    assert not any(n.startswith("nonsense") for n in by_name)
    assert {"afi.http.server.duration", "afi.contract.duration", "afi.task.duration"} <= set(by_name)
    assert telemetry.bounded_method("GET") == "GET"
    assert telemetry.bounded_method(None) == "OTHER"
    assert telemetry.bounded_name("proc_or") == "proc_or"
    assert telemetry.bounded_name("Bad Name!") == "invalid"
    assert telemetry.bounded_name(7) == "invalid"


def test_record_measure_never_raises(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError(SENTINEL)

    with captured_telemetry():
        monkeypatch.setattr(tracing.get_state().counters["contract"], "add", boom)
        telemetry.record_measure("contract", 1.0, {"afi.module": "x"})


@pytest.mark.parametrize("name", ["api", "worker", "voice", "a", "x-1"])
def test_service_name_validation_accepts(name):
    with preserved_logging():
        previous = tracing.get_state()
        try:
            telemetry.configure_telemetry(name, settings=_settings())
            assert tracing.get_state().service == name
        finally:
            tracing._install(previous, shut_previous=False)


@pytest.mark.parametrize("name", ["", "Api", "1api", "a_b", "a" * 33, "a b", SENTINEL])
def test_service_name_validation(name):
    previous = tracing.get_state()
    with pytest.raises(ValueError) as caught:
        telemetry.configure_telemetry(name, settings=_settings())
    assert SENTINEL not in str(caught.value)
    assert tracing.get_state() is previous


def test_unreachable_otlp_endpoint_does_not_slow_calls(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TIMEOUT", "1")
    previous = tracing.get_state()
    with preserved_logging():
        try:
            telemetry.configure_telemetry("test", settings=_settings(telemetry_traces="otlp"))
            assert tracing.get_state().span_processor is not None
            start = time.perf_counter()
            for _ in range(500):
                with telemetry.operation_span("kernel.load", attributes={"afi.module": "kernel"}):
                    pass
            elapsed = time.perf_counter() - start
        finally:
            current = tracing.get_state()
            tracing._install(previous, shut_previous=False)
            tracing._shutdown_state(current, 2.0)
    assert elapsed < 2.0


def test_resource_has_only_three_keys():
    with captured_telemetry("api") as cap:
        attrs = dict(tracing.get_state().tracer_provider.resource.attributes)
        with telemetry.operation_span("kernel.r"):
            pass
        span_resource = dict(cap.spans()[0].resource.attributes)
    expected = {"service.name", "service.namespace", "service.version"}
    assert set(attrs) == expected == set(span_resource)
    assert attrs["service.name"] == "afi-api"
    assert attrs["service.namespace"] == "afi"


def test_logs_carry_trace_id_of_current_span():
    with captured_telemetry():
        buf = io.StringIO()
        telemetry.configure_logging("api", stream=buf)
        with telemetry.operation_span("kernel.logs") as _:
            ids = telemetry.current_ids()
            logging.getLogger("kernel.logs").warning("inside")
        lines = [json.loads(x) for x in buf.getvalue().splitlines() if x]
    assert len(lines) == 1
    assert ids[0] is not None
    assert (lines[0]["trace_id"], lines[0]["span_id"]) == ids


def test_span_values_are_bounded_even_from_a_careless_caller():
    raw = "SENTINEL 7f3a: user@example.test, x=1!"
    with captured_telemetry() as cap:
        with telemetry.operation_span(
            "http", attributes={"afi.event": raw, "http.route": raw, "afi.request_id": raw}
        ) as span:
            span.set("afi.task", raw)
            span.set("http.response.status_code", 99999)
        with telemetry.operation_span("long", attributes={"http.route": "/" + "a" * 250}):
            pass
        with telemetry.operation_span("good", attributes={
            "afi.event": "tender created", "http.route": "/tenders/{tender_id}", "afi.request_id": "a" * 32,
        }):
            pass
        spans = cap.spans()
        text = " ".join(text_of_span(s) for s in spans)
    bad = dict(spans[0].attributes)
    assert bad["afi.event"] == bad["http.route"] == bad["afi.request_id"] == bad["afi.task"] == "invalid"
    assert bad["http.response.status_code"] == 0
    assert "SENTINEL" not in text and "user@example.test" not in text
    assert dict(spans[1].attributes)["http.route"] == "invalid"
    assert dict(spans[2].attributes) == {
        "afi.event": "tender created", "http.route": "/tenders/{tender_id}",
        "afi.request_id": "a" * 32, "afi.outcome": "ok",
    }
