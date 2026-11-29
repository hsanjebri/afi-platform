"""Providers, spans and metrics owned by the kernel. No OpenTelemetry global provider is ever set."""
import atexit
import concurrent.futures.thread  # noqa: F401  (see the note above _STATE)
import re
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib import metadata
from typing import Any

from opentelemetry.metrics import Counter, Histogram
from opentelemetry.sdk.metrics import Histogram as SdkHistogram
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF, ALWAYS_ON, ParentBased
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

from kernel.config import Settings, get_settings
from kernel.telemetry.logs import configure_logging

SERVICE_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
NAME_PATTERN = re.compile(r"^[a-z_][a-z0-9_]{0,63}$")
TASK_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
SAFE_TEXT_PATTERN = re.compile(r"^[A-Za-z0-9_.:/{}\- ]{1,200}$")
REQUEST_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
ERROR_TYPE_PATTERN = re.compile(r"^[A-Za-z0-9_.<>]{1,200}$")
METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
OUTCOMES = frozenset({"ok", "error", "cancelled"})
BUCKETS = (1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000)

SPAN_ATTRIBUTE_ALLOWLIST = frozenset({
    "afi.module", "afi.operation", "afi.outcome", "error.type",
    "http.request.method", "http.route", "http.response.status_code", "afi.request_id",
    "afi.task", "afi.event",
})

_FAMILY_KEYS: dict[str, tuple[str, ...]] = {
    "contract": ("afi.module", "afi.operation", "afi.outcome"),
    "http": ("http.request.method", "http.route", "http.response.status_code"),
    "task": ("afi.task", "afi.outcome"),
}
_FAMILY_INSTRUMENTS = {
    "contract": ("afi.contract.calls", "{call}", "afi.contract.duration"),
    "http": ("afi.http.server.requests", "{request}", "afi.http.server.duration"),
    "task": ("afi.task.runs", "{run}", "afi.task.duration"),
}
_NOT_ERRORS = (StopIteration, StopAsyncIteration, GeneratorExit)


@dataclass
class TelemetryState:
    """What the kernel keeps: its own providers, never registered globally."""

    service: str | None
    tracer_provider: TracerProvider
    meter_provider: MeterProvider
    span_processor: Any | None = None
    metric_reader: MetricReader | None = None
    counters: dict[str, Counter] = field(default_factory=dict)
    histograms: dict[str, Histogram] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.tracer = self.tracer_provider.get_tracer("afi.kernel")


def _version() -> str:
    try:
        return metadata.version("afi-platform")
    except Exception:
        return "0"


def _build_state(service: str | None, span_exporter: SpanExporter | None, metric_reader: MetricReader | None,
                 traces: str, metrics: str) -> TelemetryState:
    resource = Resource({
        "service.name": f"afi-{service or 'platform'}",
        "service.namespace": "afi",
        "service.version": _version(),
    })
    processor: Any | None = None
    if span_exporter is not None:
        processor = SimpleSpanProcessor(span_exporter)
    elif traces == "otlp":
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        processor = BatchSpanProcessor(OTLPSpanExporter())
    elif traces == "console":
        from opentelemetry.sdk.trace.export import ConsoleSpanExporter

        processor = BatchSpanProcessor(ConsoleSpanExporter())
    tracer_provider = TracerProvider(
        sampler=ParentBased(ALWAYS_ON if processor is not None else ALWAYS_OFF), resource=resource
    )
    if processor is not None:
        tracer_provider.add_span_processor(processor)

    reader = metric_reader
    if reader is None and metrics == "otlp":
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

        reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=60_000)
    elif reader is None and metrics == "console":
        from opentelemetry.sdk.metrics.export import ConsoleMetricExporter

        reader = PeriodicExportingMetricReader(ConsoleMetricExporter(), export_interval_millis=60_000)
    view = View(instrument_type=SdkHistogram, aggregation=ExplicitBucketHistogramAggregation(BUCKETS))
    meter_provider = MeterProvider(
        metric_readers=[reader] if reader is not None else [], resource=resource, views=[view]
    )
    state = TelemetryState(service, tracer_provider, meter_provider, processor, reader)
    meter = meter_provider.get_meter("afi.kernel")
    for family, (counter_name, unit, histogram_name) in _FAMILY_INSTRUMENTS.items():
        state.counters[family] = meter.create_counter(counter_name, unit=unit)
        state.histograms[family] = meter.create_histogram(histogram_name, unit="ms")
    return state


# The SDK providers re-read the process resource in an after-fork hook that submits to a thread pool. That
# module reinitialises its own lock in a fork hook too, and hooks run in registration order: it is imported
# above, before any provider exists, so its hook runs first and a forked pool process never inherits a held lock.
# Before any configure call: no processor, nothing sampled, no reader.
_STATE = _build_state(None, None, None, "none", "none")
_lock = threading.Lock()
_atexit_registered = False


def get_state() -> TelemetryState:
    return _STATE


def _shutdown_state(state: TelemetryState, timeout_s: float) -> None:
    def run() -> None:
        for step in (
            lambda: state.tracer_provider.force_flush(int(timeout_s * 1000)),
            state.tracer_provider.shutdown,
            lambda: state.meter_provider.shutdown(int(timeout_s * 1000)),
        ):
            try:
                step()
            except Exception:
                pass

    worker = threading.Thread(target=run, name="afi-telemetry-shutdown", daemon=True)
    worker.start()
    worker.join(timeout_s)


def _install(state: TelemetryState, *, shut_previous: bool) -> None:
    global _STATE, _atexit_registered
    with _lock:
        previous, _STATE = _STATE, state
        if not _atexit_registered:
            _atexit_registered = True
            atexit.register(shutdown_telemetry)
    if shut_previous and (previous.span_processor is not None or previous.metric_reader is not None):
        _shutdown_state(previous, 2.0)


def _configure(service: str, settings: Settings | None, span_exporter: SpanExporter | None,
               metric_reader: MetricReader | None, *, shut_previous: bool) -> TelemetryState:
    if not isinstance(service, str) or not SERVICE_PATTERN.match(service):
        raise ValueError("invalid service name")
    settings = settings or get_settings()
    state = _build_state(service, span_exporter, metric_reader, settings.telemetry_traces, settings.telemetry_metrics)
    _install(state, shut_previous=shut_previous)
    configure_logging(service, level=settings.log_level)
    return state


def configure_telemetry(service: str, *, settings: Settings | None = None,
                        span_exporter: SpanExporter | None = None,
                        metric_reader: MetricReader | None = None) -> None:
    """Build the kernel's own providers for this process. Exporters are off unless the settings ask."""
    _configure(service, settings, span_exporter, metric_reader, shut_previous=True)


def shutdown_telemetry(timeout_s: float = 5.0) -> None:
    try:
        _shutdown_state(_STATE, timeout_s)
    except Exception:
        pass


def bounded_name(value: object) -> str:
    return value if isinstance(value, str) and NAME_PATTERN.match(value) else "invalid"


def bounded_method(value: object) -> str:
    return value if isinstance(value, str) and value in METHODS else "OTHER"


def _bounded_value(key: str, value: object) -> object:
    if key in ("afi.module", "afi.operation"):
        return bounded_name(value)
    if key == "afi.outcome":
        return value if isinstance(value, str) and value in OUTCOMES else "invalid"
    if key == "http.request.method":
        return bounded_method(value)
    if key == "http.route":
        return value if isinstance(value, str) and 0 < len(value) <= 200 else "unmatched"
    if key == "http.response.status_code":
        return value if isinstance(value, int) and not isinstance(value, bool) and 100 <= value <= 599 else 0
    if key == "afi.task":
        return value if isinstance(value, str) and TASK_PATTERN.match(value) else "unregistered"
    return "invalid"


def span_value(key: str, value: object) -> object | None:
    """The bounded value a span attribute may carry, or None when the caller passed a non-scalar."""
    if not isinstance(value, (str, int, float, bool)):
        return None
    if key in ("afi.module", "afi.operation", "afi.outcome", "http.request.method"):
        return _bounded_value(key, value)
    if key == "http.response.status_code":
        return value if isinstance(value, int) and not isinstance(value, bool) and 100 <= value <= 599 else 0
    if key in ("afi.task", "afi.event", "http.route"):
        return value if isinstance(value, str) and SAFE_TEXT_PATTERN.match(value) else "invalid"
    if key == "afi.request_id":
        return value if isinstance(value, str) and REQUEST_ID_PATTERN.match(value) else "invalid"
    if key == "error.type":
        return value if isinstance(value, str) and ERROR_TYPE_PATTERN.match(value) else "invalid"
    return "invalid"


def record_measure(family: str, duration_ms: float, attributes: Mapping[str, object] | None = None) -> None:
    """Count one call and record its duration; keeps the family's keys with bounded values. Never raises."""
    try:
        keys = _FAMILY_KEYS.get(family)
        if keys is None:
            return
        state = _STATE
        bounded = {k: _bounded_value(k, v) for k, v in (attributes or {}).items() if k in keys}
        state.counters[family].add(1, bounded)
        state.histograms[family].record(max(float(duration_ms), 0.0), bounded)
    except Exception:
        pass


class SpanHandle:
    """What operation_span yields: allowlisted attributes and a sticky outcome."""

    def __init__(self, span: Span | None) -> None:
        self._span = span
        self.outcome: str | None = None

    def set(self, key: str, value: object) -> None:
        if self._span is None or key not in SPAN_ATTRIBUTE_ALLOWLIST:
            return
        bounded = span_value(key, value)
        if bounded is not None:
            try:
                self._span.set_attribute(key, bounded)  # type: ignore[arg-type]
            except Exception:
                pass

    def set_outcome(self, outcome: str) -> None:
        if outcome in OUTCOMES:
            self.outcome = outcome


def outcome_of(explicit: str | None, exc: BaseException | None) -> str:
    """Resolve the final outcome: an explicit error is kept, stop exceptions are not errors."""
    if explicit == "error":
        return "error"
    if exc is None or isinstance(exc, _NOT_ERRORS):
        return explicit or "ok"
    return "error" if isinstance(exc, Exception) else "cancelled"


def _finish_span(span: Span | None, outcome: str, exc: BaseException | None) -> None:
    """Write the outcome, the exception class and an ERROR status without description. Does not end the span."""
    if span is None:
        return
    try:
        span.set_attribute("afi.outcome", outcome)
        if exc is not None and outcome != "ok" and not isinstance(exc, _NOT_ERRORS):
            span.set_attribute("error.type", type(exc).__qualname__)
        if outcome == "error":
            span.set_status(Status(StatusCode.ERROR))
    except Exception:
        pass


@contextmanager
def operation_span(name: str, *, kind: SpanKind = SpanKind.INTERNAL,
                   attributes: Mapping[str, object] | None = None) -> Iterator[SpanHandle]:
    """A current span under the allowlist; re-raises the same exception; its own telemetry never raises."""
    manager = None
    span: Span | None = None
    try:
        allowed = {
            k: b for k, v in (attributes or {}).items()
            if k in SPAN_ATTRIBUTE_ALLOWLIST and (b := span_value(k, v)) is not None
        }
        manager = _STATE.tracer.start_as_current_span(
            name, kind=kind, attributes=allowed, record_exception=False, set_status_on_exception=False
        )
        span = manager.__enter__()
    except Exception:
        manager, span = None, None
    handle = SpanHandle(span)
    exc: BaseException | None = None
    try:
        yield handle
    except BaseException as caught:
        exc = caught
        raise
    finally:
        _finish_span(span, outcome_of(handle.outcome, exc), exc)
        if manager is not None:
            try:
                manager.__exit__(None, None, None)
            except Exception:
                pass

