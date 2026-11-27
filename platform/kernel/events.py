"""In-process event bus. Modules publish facts ("proc_contracts.alert_raised"); others subscribe.

Handlers run synchronously, in subscription order; a failing handler is logged and does not
stop the others. A Redis/Celery transport can replace `publish` later without changing callers.
"""
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from kernel.telemetry import get_logger

log = get_logger("kernel.events")


@dataclass(frozen=True)
class Event:
    name: str                 # "<module>.<fact>", e.g. "proc_contracts.alert_raised"
    payload: dict[str, Any]
    source: str               # publishing module
    at: datetime = field(default_factory=lambda: datetime.now(UTC))


Handler = Callable[[Event], Any]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, name: str, handler: Handler) -> None:
        """name may be an exact event name or "*" for every event."""
        self._handlers[name].append(handler)

    def unsubscribe(self, name: str, handler: Handler) -> None:
        if handler in self._handlers.get(name, []):
            self._handlers[name].remove(handler)

    def publish(self, event: Event) -> int:
        """Deliver to subscribers; returns how many handlers succeeded."""
        ok = 0
        for handler in [*self._handlers.get(event.name, []), *self._handlers.get("*", [])]:
            try:
                handler(event)
                ok += 1
            except Exception:
                log.exception("event handler failed: %s -> %r", event.name, handler)
        return ok


bus = EventBus()  # process-wide default
