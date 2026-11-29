"""Concurrency limiter: a cap on simultaneous provider calls per model, with a reserve for `live` calls (#23).

A model with `max_concurrent` set admits at most that many calls at once, summed over both priority
classes. A `live` call is admitted while the total is below `max_concurrent`; a `background` (night) call
only while it is below `max_concurrent - live_reserve`, so a night job can never take the places kept for
priority calls. A refusal is immediate: nothing is queued and nothing is evicted.

`MemoryLimiter` counts inside one process. `RedisLimiter` (below) shares the count between the api, worker
and voice processes. A lease holds a model id and a class, never a payload, a task name or a person.
"""
import threading
from collections.abc import Callable
from typing import Protocol, TypeVar

from modules.inference.adapters.base import ProviderError
from modules.inference.contract import Priority
from modules.inference.registry import ModelEntry

T = TypeVar("T")


class Lease(Protocol):
    def release(self) -> None: ...


class _Lease:
    """Gives its place back once; a second `release` does nothing."""

    def __init__(self, on_release: Callable[[], None]) -> None:
        self._on_release: Callable[[], None] | None = on_release
        self._lock = threading.Lock()

    def release(self) -> None:
        with self._lock:
            fn, self._on_release = self._on_release, None
        if fn is not None:
            fn()


class _NoLease:
    def release(self) -> None:
        return None


NO_LEASE: Lease = _NoLease()  # the lease of a model with no cap


def limit_for(model: ModelEntry, priority: Priority) -> int | None:
    """Total places a call of this class may find taken before it is refused (None = no cap).

    Fails closed on a value outside the contract: it counts as `background`, the stricter class."""
    cap = model.max_concurrent
    if cap is None:
        return None
    return cap if priority == "live" else max(0, cap - model.live_reserve)


class Limiter(Protocol):
    def acquire(self, model: ModelEntry, priority: Priority, deadline_s: float,
                hold_s: float | None = None) -> Lease | None:
        """A lease, or None when the model is full for this class (or the limiter cannot tell in time).

        `deadline_s` bounds the time this call may take; `hold_s` (default `deadline_s`) is how long a
        shared lease may live before it expires on its own."""
        ...


class MemoryLimiter:
    """Per-process counts behind one lock."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[str, int] = {}

    def acquire(self, model: ModelEntry, priority: Priority, deadline_s: float,
                hold_s: float | None = None) -> Lease | None:
        limit = limit_for(model, priority)
        if limit is None:
            return NO_LEASE
        return self._take(model.id, limit)

    def _take(self, model_id: str, limit: int) -> Lease | None:
        with self._lock:
            held = self._held.get(model_id, 0)
            if held >= limit:
                return None
            self._held[model_id] = held + 1
        return _Lease(lambda: self._give_back(model_id))

    def _give_back(self, model_id: str) -> None:
        with self._lock:
            self._held[model_id] = max(0, self._held.get(model_id, 0) - 1)

    def held(self, model_id: str) -> int:
        with self._lock:
            return self._held.get(model_id, 0)


def with_lease(limiter: Limiter, model: ModelEntry, priority: Priority, deadline_s: float,
               fn: Callable[[], T]) -> T:
    """Run `fn` holding a place on `model`; raise `ProviderError("busy")` when there is none."""
    lease = limiter.acquire(model, priority, deadline_s)
    if lease is None:
        raise ProviderError("busy")
    try:
        return fn()
    finally:
        lease.release()
