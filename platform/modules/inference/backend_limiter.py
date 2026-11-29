"""Per-backend concurrency limit that serves live calls before background ones.

Pure and in-process: no I/O, no thread of its own, no network. It sees a provider key, a priority and
counters, never a prompt, a reply or a datum. State is per process (api, worker and voice do not see each
other); sharing it through Redis is out of scope.

Three rules, because a priority queue alone is not enough (limit 1 and a background call already running
would still make the live call wait):
1. a freed slot goes to a waiting live call before any background call; a background call is admitted only
   while no live call waits;
2. preemption: a live call that finds the backend full takes the slot back from the most recent running
   background call by setting its `abort` event (one background call per waiting live call); the aborted
   call releases the slot and is queued again by the caller;
3. an adapter that cannot abort is bounded by the caller (`hold_max_s`, see `Slot.hold_max_s`).

`acquire` waits on a condition against an absolute monotonic deadline and raises `LimiterBusy` when the
deadline is reached with no slot. A slot is released by `release()` (idempotent) or by leaving its `with`.
"""
import threading
import time
from collections import deque
from collections.abc import Callable
from types import TracebackType

from pydantic import BaseModel, ConfigDict, Field

from modules.inference.contract import Priority


class LimiterBusy(Exception):
    """No slot before the deadline."""


class LimiterState(BaseModel):
    model_config = ConfigDict(frozen=True)

    running: int = Field(ge=0)
    waiting_live: int = Field(ge=0)
    waiting_background: int = Field(ge=0)


class Slot:
    """One running call. `abort` is set when a live call takes the slot back (background slots only)."""

    def __init__(self, owner: "BackendLimiter | None", priority: Priority, abort: threading.Event | None,
                 hold_max_s: float | None = None) -> None:
        self._owner = owner
        self.priority = priority
        self.abort = abort
        self.hold_max_s = hold_max_s  # set by the caller when the backend's adapter cannot abort
        self._released = False

    @property
    def preempted(self) -> bool:
        return self.abort is not None and self.abort.is_set()

    def release(self) -> None:
        if self._owner is None:
            return
        self._owner._release(self)

    def __enter__(self) -> "Slot":
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.release()


class _Waiter:
    __slots__ = ("priority", "abort", "slot")

    def __init__(self, priority: Priority, abort: threading.Event) -> None:
        self.priority = priority
        self.abort = abort
        self.slot: Slot | None = None


class BackendLimiter:
    def __init__(self, limit: int, clock: Callable[[], float] = time.monotonic) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self._limit = limit
        self._clock = clock
        self._cond = threading.Condition()
        self._running: list[Slot] = []  # admission order: the newest is last
        self._live: deque[_Waiter] = deque()
        self._background: deque[_Waiter] = deque()

    @property
    def limit(self) -> int:
        return self._limit

    def snapshot(self) -> LimiterState:
        with self._cond:
            return LimiterState(running=len(self._running), waiting_live=len(self._live),
                                waiting_background=len(self._background))

    def acquire(self, priority: Priority, deadline: float, abort: threading.Event | None = None) -> Slot:
        """A slot, or `LimiterBusy` when `deadline` (absolute, on the limiter's clock) is reached first.

        A free slot is granted at once, whatever the deadline. `abort` is the event the limiter sets if a
        live call takes this slot back; one is created when none is given.
        """
        waiter = _Waiter(priority, abort if abort is not None else threading.Event())
        queue = self._live if priority == "live" else self._background
        with self._cond:
            queue.append(waiter)
            try:
                self._dispatch()
                if waiter.slot is None and priority == "live":
                    self._preempt()
                while waiter.slot is None:
                    remaining = deadline - self._clock()
                    if remaining <= 0:
                        raise LimiterBusy
                    self._cond.wait(remaining)
            except BaseException:
                if waiter.slot is not None:  # granted at the same moment: give it back
                    self._release_locked(waiter.slot)
                else:
                    self._leave(queue, waiter)
                raise
            return waiter.slot

    # -- internals, all under the condition's lock ------------------------------------------------

    def _dispatch(self) -> None:
        granted = False
        while len(self._running) < self._limit:
            if self._live:
                waiter = self._live.popleft()
            elif self._background:
                waiter = self._background.popleft()
            else:
                break
            slot = Slot(self, waiter.priority, waiter.abort)
            waiter.slot = slot
            self._running.append(slot)
            granted = True
        if granted:
            self._cond.notify_all()

    def _preempt(self) -> None:
        """One abort per waiting live call, newest running background call first."""
        already = sum(1 for s in self._running if s.priority == "background" and s.preempted)
        need = len(self._live) - already
        for slot in reversed(self._running):
            if need <= 0:
                break
            if slot.priority == "background" and not slot.preempted and slot.abort is not None:
                slot.abort.set()
                need -= 1

    def _leave(self, queue: deque[_Waiter], waiter: _Waiter) -> None:
        try:
            queue.remove(waiter)
        except ValueError:
            pass
        self._dispatch()  # a call that waited behind the one that left may now be admitted

    def _release(self, slot: Slot) -> None:
        with self._cond:
            self._release_locked(slot)

    def _release_locked(self, slot: Slot) -> None:
        if slot._released:
            return
        slot._released = True
        try:
            self._running.remove(slot)
        except ValueError:
            pass
        self._dispatch()
        self._cond.notify_all()


PASSTHROUGH = Slot(None, "live", None)


class Limiters:
    """One `BackendLimiter` per provider key, built lazily. A limit of 0 means unlimited: a no-op slot."""

    def __init__(self, default_limit: int = 0, overrides: dict[str, int] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._default = default_limit
        self._overrides = dict(overrides or {})
        self._clock = clock
        self._lock = threading.Lock()
        self._by_provider: dict[str, BackendLimiter] = {}

    def limit_for(self, provider: str) -> int:
        return self._overrides.get(provider, self._default)

    def limited(self, provider: str) -> bool:
        return self.limit_for(provider) > 0

    def acquire(self, provider: str, priority: Priority, deadline: float, *,
                hold_max_s: float | None = None) -> Slot:
        limit = self.limit_for(provider)
        if limit <= 0:
            return PASSTHROUGH
        with self._lock:
            limiter = self._by_provider.get(provider)
            if limiter is None:
                limiter = self._by_provider[provider] = BackendLimiter(limit, self._clock)
        slot = limiter.acquire(priority, deadline)
        slot.hold_max_s = hold_max_s if priority == "background" else None
        return slot

    def snapshot(self) -> dict[str, LimiterState]:
        with self._lock:
            items = list(self._by_provider.items())
        return {provider: limiter.snapshot() for provider, limiter in items}
