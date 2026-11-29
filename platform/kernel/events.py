"""Event bus. Modules publish facts ("proc_contracts.alert_raised"); others subscribe.

Two modes:
- memory (default): `publish` runs the subscribers in the calling process, synchronously, in
  subscription order (exact name first, then "*"); a failing handler is logged and does not stop
  the others.
- transport: after `use_transport(...)`, `publish` only sends the event, as a JSON envelope, to the
  transport; no handler runs in the publisher. The handlers run in the consumers of each role
  (api, worker, voice), which call `deliver`.

Delivery with a transport is at least once: a handler may see the same `Event.id` more than once
(after a failure of any handler of the event, a crash before acknowledgement, a reclaim) and must
tolerate it. Subscribe before a consumer starts: an event with no handler in a process counts as
handled there. `publish` never raises because the transport failed (the failure is logged with the
event name and id); it does raise for a payload that is not JSON, in both modes. Over the envelope a
tuple comes back as a list and a non-string key as a string; pass `model_dump(mode="json")`.

Logs never carry a payload, an exception message or a handler repr.
"""
import json
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, NamedTuple, Protocol
from uuid import uuid4

from opentelemetry.trace import SpanKind

from kernel.telemetry import capture, clean_carrier, get_logger, restored
from kernel.telemetry.tracing import operation_span

log = get_logger("kernel.events")

ENVELOPE_VERSION = 1


@dataclass(frozen=True)
class Event:
    name: str                 # "<module>.<fact>", e.g. "proc_contracts.alert_raised"
    payload: dict[str, Any]
    source: str               # publishing module
    at: datetime = field(default_factory=lambda: datetime.now(UTC))
    id: str = field(default_factory=lambda: uuid4().hex)
    trace: dict[str, str] = field(default_factory=dict, compare=False, repr=False)  # ids only


class Delivery(NamedTuple):
    ok: int        # handlers that returned
    failed: int    # handlers that raised


class EventDecodeError(ValueError):
    """An envelope that cannot become an Event; the message names the defect, never a value."""


def encode_event(event: Event) -> str:
    """JSON envelope. TypeError for a non-JSON payload, ValueError for NaN/inf or a naive `at`."""
    if event.at.tzinfo is None or event.at.utcoffset() is None:
        raise ValueError("event time must be timezone-aware")
    envelope: dict[str, Any] = {
        "v": ENVELOPE_VERSION,
        "id": event.id,
        "name": event.name,
        "source": event.source,
        "at": event.at.isoformat(),
        "payload": event.payload,
    }
    trace = clean_carrier(event.trace)
    if trace:
        envelope["trace"] = trace
    return json.dumps(
        envelope,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def _reject_constant(_: str) -> Any:
    raise ValueError("non-finite number")


def decode_event(data: str | bytes) -> Event:
    try:
        obj = json.loads(data, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise EventDecodeError(f"invalid JSON at position {exc.pos}") from None
    except UnicodeDecodeError:
        raise EventDecodeError("invalid UTF-8") from None
    except ValueError:
        raise EventDecodeError("invalid JSON: non-finite number") from None
    if not isinstance(obj, dict):
        raise EventDecodeError("envelope is not an object")
    for key in ("v", "id", "name", "source", "at", "payload"):
        if key not in obj:
            raise EventDecodeError(f"missing key: {key}")
    version = obj["v"]
    if isinstance(version, bool) or version != ENVELOPE_VERSION:
        raise EventDecodeError("unsupported version")
    for key in ("id", "name", "source", "at"):
        if not isinstance(obj[key], str):
            raise EventDecodeError(f"wrong type: {key}")
    if not obj["id"]:
        raise EventDecodeError("empty id")
    if not obj["name"]:
        raise EventDecodeError("empty name")
    if not isinstance(obj["payload"], dict):
        raise EventDecodeError("wrong type: payload")
    try:
        at = datetime.fromisoformat(obj["at"])
    except ValueError:
        raise EventDecodeError("unparsable at") from None
    if at.tzinfo is None or at.utcoffset() is None:
        raise EventDecodeError("naive at")
    return Event(name=obj["name"], payload=obj["payload"], source=obj["source"], at=at, id=obj["id"],
                 trace=clean_carrier(obj.get("trace")))


class Transport(Protocol):
    def send(self, envelope: str) -> None: ...


Handler = Callable[[Event], Any]


def _handler_name(handler: Handler) -> str:
    return getattr(handler, "__qualname__", None) or type(handler).__qualname__


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)
        self._transport: Transport | None = None

    def subscribe(self, name: str, handler: Handler) -> None:
        """name may be an exact event name or "*" for every event."""
        self._handlers[name].append(handler)

    def unsubscribe(self, name: str, handler: Handler) -> None:
        if handler in self._handlers.get(name, []):
            self._handlers[name].remove(handler)

    def use_transport(self, transport: Transport | None) -> None:
        self._transport = transport

    @property
    def transport(self) -> Transport | None:
        return self._transport

    def registered_names(self) -> frozenset[str]:
        """Exact-name subscriptions, without "*"."""
        return frozenset(name for name, handlers in self._handlers.items() if handlers and name != "*")

    def deliver(self, event: Event) -> Delivery:
        """Run the local subscribers (exact name, then "*"); a failing handler is skipped."""
        ok = failed = 0
        name = event.name if event.name in self.registered_names() else "unknown"
        with restored(event.trace), operation_span(
            "event deliver", kind=SpanKind.CONSUMER, attributes={"afi.event": name}
        ) as span:
            for handler in [*self._handlers.get(event.name, []), *self._handlers.get("*", [])]:
                try:
                    handler(event)
                    ok += 1
                except Exception as exc:
                    failed += 1
                    tb = exc.__traceback__
                    while tb is not None and tb.tb_next is not None:
                        tb = tb.tb_next
                    where = (tb.tb_frame.f_code.co_filename, tb.tb_lineno) if tb else ("?", 0)
                    log.error(
                        "event handler failed: %s %s -> %s: %s at %s:%d",
                        name, event.id, _handler_name(handler), type(exc).__name__, *where,  # bounded name only
                    )
            if failed:
                span.set_outcome("error")
        return Delivery(ok, failed)

    def dispatch(self, event: Event) -> int:
        """Deliver locally; returns how many handlers succeeded."""
        return self.deliver(event).ok

    def publish(self, event: Event) -> int:
        """Memory mode: deliver locally, return how many handlers succeeded. With a transport:
        send the envelope, run no handler, return 0. Raises only for a payload that is not JSON."""
        if not event.trace:
            carried = capture()
            if carried:
                event = replace(event, trace=carried)
        envelope = encode_event(event)
        transport = self._transport
        if transport is None:
            return self.dispatch(event)
        try:
            transport.send(envelope)
        except Exception as exc:
            log.error("event not sent: %s %s (%s)", event.name, event.id, type(exc).__name__)
        return 0


bus = EventBus()  # process-wide default
