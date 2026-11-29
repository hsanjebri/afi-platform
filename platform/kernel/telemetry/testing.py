"""Test helpers: in-memory span and metric capture, and a logging state that is restored afterwards."""
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry.sdk.metrics import Counter, Histogram
from opentelemetry.sdk.metrics.export import AggregationTemporality, InMemoryMetricReader
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from kernel.config import Settings
from kernel.telemetry import logs as logs_module
from kernel.telemetry import tracing

_LOGGERS = (
    "", "afi", "app", "kernel", "modules", "uvicorn", "uvicorn.error", "uvicorn.access", "celery",
)


@contextmanager
def preserved_logging() -> Iterator[None]:
    saved = {}
    for name in _LOGGERS:
        lg = logging.getLogger(name)
        saved[name] = (list(lg.handlers), lg.level, lg.disabled, lg.propagate)
    service = logs_module._service
    try:
        yield
    finally:
        for name, (handlers, level, disabled, propagate) in saved.items():
            lg = logging.getLogger(name)
            lg.handlers[:] = handlers
            lg.setLevel(level)
            lg.disabled = disabled
            lg.propagate = propagate
        logs_module._service = service


class Captured:
    def __init__(self, exporter: InMemorySpanExporter, reader: InMemoryMetricReader) -> None:
        self._exporter = exporter
        self._reader = reader
        self._points: list[tuple[str, dict[str, Any], float]] = []

    def spans(self) -> tuple[ReadableSpan, ...]:
        return self._exporter.get_finished_spans()

    def points(self) -> list[tuple[str, dict[str, Any], float]]:
        """Flattened (metric name, attributes, value); a histogram's value is its sum."""
        data = self._reader.get_metrics_data()
        for resource_metrics in (data.resource_metrics if data else ()):
            for scope_metrics in resource_metrics.scope_metrics:
                for metric in scope_metrics.metrics:
                    for point in metric.data.data_points:
                        value = point.value if hasattr(point, "value") else point.sum
                        self._points.append((metric.name, dict(point.attributes or {}), value))
        return list(self._points)

    def clear(self) -> None:
        self._exporter.clear()
        self.points()  # delta temporality: reading drains what was recorded so far
        self._points.clear()


@contextmanager
def captured_telemetry(service: str = "test") -> Iterator[Captured]:
    """Configure in-memory exporters; on exit restore the previous providers and logging state."""
    exporter = InMemorySpanExporter()
    reader = InMemoryMetricReader(preferred_temporality={
        Counter: AggregationTemporality.DELTA, Histogram: AggregationTemporality.DELTA,
    })
    previous = tracing.get_state()
    with preserved_logging():
        state = tracing._configure(
            service, Settings(), exporter, reader, shut_previous=False
        )
        try:
            yield Captured(exporter, reader)
        finally:
            tracing._install(previous, shut_previous=False)
            tracing._shutdown_state(state, 1.0)


def text_of_span(span: ReadableSpan) -> str:
    """Everything a span would export, as one string: name, attributes, events, status, links, resource."""
    parts: list[str] = [span.name, repr(dict(span.attributes or {}))]
    for event in span.events:
        parts.append(f"{event.name}{dict(event.attributes or {})!r}")
    parts.append(span.status.description or "")
    for link in span.links:
        parts.append(f"{link.context!r}{dict(link.attributes or {})!r}")
    parts.append(repr(dict(span.resource.attributes)))
    return "\n".join(parts)
