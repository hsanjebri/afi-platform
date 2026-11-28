"""Request id and trace carrier: minted on the server, validated wherever one is carried."""
import contextlib
import re
import uuid
from collections.abc import Iterator
from contextvars import ContextVar

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

MINTED_ID_PATTERN = re.compile(r"^[0-9a-f]{32}\Z")  # \Z, not $: $ would also accept a trailing newline
TRACEPARENT_PATTERN = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}\Z")

REQUEST_ID_KEY = "afi_request_id"
TRACEPARENT_KEY = "traceparent"

_request_id: ContextVar[str | None] = ContextVar("afi_request_id", default=None)
_propagator = TraceContextTextMapPropagator()


def new_request_id() -> str:
    return uuid.uuid4().hex


def current_request_id() -> str | None:
    return _request_id.get()


@contextlib.contextmanager
def request_scope() -> Iterator[str]:
    """Set a freshly minted request id for the block. No outside id is accepted."""
    request_id = new_request_id()
    token = _request_id.set(request_id)
    try:
        yield request_id
    finally:
        _request_id.reset(token)


def current_ids() -> tuple[str | None, str | None]:
    """Trace id and span id of the current span in hex, or (None, None)."""
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return None, None
    return format(span_context.trace_id, "032x"), format(span_context.span_id, "016x")


def capture() -> dict[str, str]:
    """The carrier for the current request: only the two valid keys, no baggage."""
    carrier: dict[str, str] = {}
    request_id = _request_id.get()
    if request_id is not None and MINTED_ID_PATTERN.match(request_id):
        carrier[REQUEST_ID_KEY] = request_id
    holder: dict[str, str] = {}
    _propagator.inject(holder)
    traceparent = holder.get(TRACEPARENT_KEY)
    if isinstance(traceparent, str) and _valid_traceparent(traceparent):
        carrier[TRACEPARENT_KEY] = traceparent
    return carrier


def _valid_traceparent(value: str) -> bool:
    if not TRACEPARENT_PATTERN.match(value):
        return False
    _, trace_id, span_id, _ = value.split("-")
    return int(trace_id, 16) != 0 and int(span_id, 16) != 0


def clean_carrier(value: object) -> dict[str, str]:
    """Keep only the two known keys with well-formed str values; anything else gives {}."""
    try:
        if not isinstance(value, dict):
            return {}
        cleaned: dict[str, str] = {}
        request_id = value.get(REQUEST_ID_KEY)
        if isinstance(request_id, str) and MINTED_ID_PATTERN.match(request_id):
            cleaned[REQUEST_ID_KEY] = request_id
        traceparent = value.get(TRACEPARENT_KEY)
        if isinstance(traceparent, str) and _valid_traceparent(traceparent):
            cleaned[TRACEPARENT_KEY] = traceparent
        return cleaned
    except Exception:  # a hostile mapping must not break the caller
        return {}


@contextlib.contextmanager
def restored(carrier: object) -> Iterator[str]:
    """Run the block under the carried trace and request id, or a fresh request id."""
    cleaned = clean_carrier(carrier)
    ctx = _propagator.extract(cleaned, context=otel_context.Context())
    request_id = cleaned.get(REQUEST_ID_KEY) or new_request_id()
    context_token = otel_context.attach(ctx)
    id_token = _request_id.set(request_id)
    try:
        yield request_id
    finally:
        _request_id.reset(id_token)
        otel_context.detach(context_token)
