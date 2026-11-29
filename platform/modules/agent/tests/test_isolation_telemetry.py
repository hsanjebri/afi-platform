import contextvars

from kernel.telemetry import current_request_id, request_scope
from kernel.telemetry.tracing import get_state
from kernel.telemetry.testing import captured_telemetry
from modules.agent.isolation import run_isolated
from opentelemetry import trace


def test_request_id_and_trace_reach_graph_nodes():
    with captured_telemetry():
        with request_scope() as request_id, get_state().tracer.start_as_current_span("outer") as outer:
            outer_ctx = outer.get_span_context()
            assert outer_ctx.is_valid and outer_ctx.trace_id != 0 and outer_ctx.span_id != 0

            def node() -> tuple[str | None, int, int]:
                inner = trace.get_current_span().get_span_context()
                return current_request_id(), inner.trace_id, inner.span_id

            seen_id, trace_id, span_id = run_isolated(node)
    assert seen_id == request_id
    assert trace_id == outer_ctx.trace_id
    assert span_id == outer_ctx.span_id
    assert current_request_id() is None


def test_foreign_contextvar_still_invisible():
    foreign = contextvars.ContextVar("foreign_state", default="unset")
    token = foreign.set("SENTINEL-7f3a")
    try:
        with request_scope():
            assert run_isolated(foreign.get) == "unset"
    finally:
        foreign.reset(token)
