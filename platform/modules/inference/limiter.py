"""Concurrency limiter: a cap on simultaneous provider calls per model, with a reserve for `live` calls (#23).

A model with `max_concurrent` set admits at most that many calls at once, summed over both priority
classes. A `live` call is admitted while the total is below `max_concurrent`; a `background` (night) call
only while it is below `max_concurrent - live_reserve`, so a night job can never take the places kept for
priority calls. A refusal is immediate: nothing is queued and nothing is evicted.

Two caps coexist. The per-model cap above (`Limiter`, `MemoryLimiter`, `RedisLimiter`) bounds the calls
a single model may run; the per-backend queue below (`Limiters`, `BackendLimiter`) bounds one provider
key, serves a waiting `live` call before any `background` one and lets a live call take its place back
from a background call that can abort. `_service` takes both: the model lease for the attempt, the
backend slot for the whole stream.

`MemoryLimiter` counts inside one process. `RedisLimiter` (below) shares the count between the api, worker
and voice processes. A lease holds a model id and a class, never a payload, a task name or a person.

Shared state (D5, D6). A lease is a member of a Redis sorted set per `model:class`, scored by its expiry
(Redis time), so a call that died without releasing frees its place by itself. Redis may disappear or lose
its keys:
- an epoch key records when the counts started; when an acquisition finds it missing, it is recreated and,
  for `grace_s` (the longest possible lease life), no `background` call is admitted on any limited model
  while `live` calls are still admitted up to `max_concurrent`: every call that started before the loss has
  ended once the grace is over, so the counts are exact again;
- a process that holds a Redis lease never takes a lease from the in-process fallback, and a process that
  holds a fallback lease never switches to Redis (it never holds leases in both stores); when Redis fails
  while this process holds a Redis lease, the attempt is refused (live included);
- every Redis operation runs on its own thread inside the budget of the attempt; one that cannot finish in
  time counts as a failure, opens a breaker, and a late release is swallowed (expiry by score).
"""
import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable
from types import TracebackType
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from modules.inference.adapters.base import ProviderError
from modules.inference.contract import Priority
from modules.inference.registry import ModelEntry

log = logging.getLogger("afi.inference.limiter")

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


# -- Redis ---------------------------------------------------------------------------------------

# KEYS: live set, background set, epoch. ARGV: now override (ms, '' = Redis TIME), total limit, class,
# token, lease life (ms), grace (ms). Returns 1 when a place was taken, 0 when refused.
_ACQUIRE = """
local now
if ARGV[1] ~= '' then now = tonumber(ARGV[1]) else
  local t = redis.call('TIME'); now = t[1] * 1000 + math.floor(t[2] / 1000) end
local epoch = redis.call('GET', KEYS[3])
if not epoch then redis.call('SET', KEYS[3], string.format('%.0f', now)); epoch = now else epoch = tonumber(epoch) end
if ARGV[3] == 'background' and now - epoch < tonumber(ARGV[6]) then return 0 end
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', string.format('%.0f', now))
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', string.format('%.0f', now))
if redis.call('ZCARD', KEYS[1]) + redis.call('ZCARD', KEYS[2]) >= tonumber(ARGV[2]) then return 0 end
local own = KEYS[2]
if ARGV[3] == 'live' then own = KEYS[1] end
redis.call('ZADD', own, string.format('%.0f', now + tonumber(ARGV[5])), ARGV[4])
redis.call('PEXPIRE', own, string.format('%.0f', tonumber(ARGV[5]) + 1000))
return 1
"""


class LeaseStore(Protocol):
    """The shared side of the limiter. Raises on any failure: the limiter decides what a failure means."""

    def acquire(self, model_id: str, priority: Priority, limit: int, token: str, hold_s: float,
                grace_s: float) -> bool: ...

    def release(self, model_id: str, priority: Priority, token: str) -> None: ...


class RedisLeaseStore:
    def __init__(self, url: str, *, prefix: str = "afi:inference:limit:v1:", socket_timeout_s: float = 0.2,
                 now_ms: Callable[[], int] | None = None) -> None:
        import redis

        self._prefix = prefix
        self._now_ms = now_ms  # tests only: an exact clock for the boundaries; None = Redis TIME
        self._client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=socket_timeout_s,
                                            socket_connect_timeout=socket_timeout_s)
        self._acquire = self._client.register_script(_ACQUIRE)

    def key(self, model_id: str, priority: Priority) -> str:
        return f"{self._prefix}{model_id}:{'live' if priority == 'live' else 'background'}"

    def epoch_key(self) -> str:
        return f"{self._prefix}epoch"

    def acquire(self, model_id: str, priority: Priority, limit: int, token: str, hold_s: float,
                grace_s: float) -> bool:
        klass = "live" if priority == "live" else "background"
        now = "" if self._now_ms is None else str(self._now_ms())
        granted = self._acquire(
            keys=[self.key(model_id, "live"), self.key(model_id, "background"), self.epoch_key()],
            args=[now, limit, klass, token, int(hold_s * 1000), int(grace_s * 1000)])
        return bool(granted)

    def release(self, model_id: str, priority: Priority, token: str) -> None:
        self._client.zrem(self.key(model_id, priority), token)


class RedisLimiter:
    """The shared limiter, with the in-process fallback described in the module docstring."""

    def __init__(self, store: LeaseStore, *, grace_s: float, lease_margin_s: float = 5.0, breaker_s: float = 30.0,
                 release_timeout_s: float = 0.2, clock: Callable[[], float] = time.monotonic) -> None:
        self._store = store
        self._grace_s = grace_s
        self._margin_s = lease_margin_s
        self._breaker_s = breaker_s
        self._release_timeout_s = release_timeout_s
        self._clock = clock
        self._memory = MemoryLimiter()
        self._lock = threading.Lock()
        self._redis_held = 0  # Redis leases held (or being asked for) by this process
        self._mem_held = 0
        self._open_until = 0.0
        self.failures = 0

    def acquire(self, model: ModelEntry, priority: Priority, deadline_s: float,
                hold_s: float | None = None) -> Lease | None:
        limit = limit_for(model, priority)
        if limit is None:
            return NO_LEASE
        if limit <= 0:
            return None
        hold = (deadline_s if hold_s is None else hold_s) + self._margin_s
        with self._lock:
            if self._mem_held > 0:
                self._mem_held += 1  # no switch to Redis while a fallback lease is held
                use_redis = False
            elif self._clock() < self._open_until:
                if self._redis_held > 0:
                    return None
                self._mem_held += 1
                use_redis = False
            else:
                self._redis_held += 1
                use_redis = True
        if not use_redis:
            return self._memory_lease(model, limit)
        token = uuid.uuid4().hex
        ok, granted = self._bounded(
            lambda: self._store.acquire(model.id, priority, limit, token, hold, self._grace_s), deadline_s)
        if ok and granted:
            return _Lease(lambda: self._release_redis(model.id, priority, token))
        with self._lock:
            self._redis_held -= 1
            if ok:
                return None  # Redis answered: the model is full for this class
            if self._redis_held > 0:
                return None  # Redis failed while this process holds a Redis lease: busy, never the fallback
            self._mem_held += 1
        return self._memory_lease(model, limit)

    def _memory_lease(self, model: ModelEntry, limit: int) -> Lease | None:
        lease = self._memory._take(model.id, limit)
        if lease is None:
            with self._lock:
                self._mem_held -= 1
            return None
        return _Lease(lambda: self._release_memory(lease))

    def _release_memory(self, lease: Lease) -> None:
        lease.release()
        with self._lock:
            self._mem_held -= 1

    def _release_redis(self, model_id: str, priority: Priority, token: str) -> None:
        try:
            with self._lock:
                skip = self._clock() < self._open_until
            if not skip:
                self._bounded(lambda: self._store.release(model_id, priority, token), self._release_timeout_s)
        finally:
            with self._lock:
                self._redis_held -= 1

    def _bounded(self, fn: Callable[[], Any], limit_s: float) -> tuple[bool, Any]:
        """(True, value) when `fn` finished within `limit_s`; (False, None) after a timeout or an error,
        which also opens the breaker. `fn` runs on its own daemon thread, so a stalled store cannot hold
        the caller (nor block another caller)."""
        if limit_s <= 0:
            return False, None
        box: dict[str, Any] = {}
        done = threading.Event()

        def run() -> None:
            try:
                box["value"] = fn()
            except BaseException as exc:  # noqa: BLE001 - reported to the waiting caller
                box["error"] = exc
            finally:
                done.set()

        threading.Thread(target=run, name="inference-limiter", daemon=True).start()
        if not done.wait(limit_s):
            self._trip("timeout")
            return False, None
        if "error" in box:
            self._trip(type(box["error"]).__name__)
            return False, None
        return True, box.get("value")

    def _trip(self, reason: str) -> None:
        with self._lock:
            self.failures += 1
            self._open_until = self._clock() + self._breaker_s
        log.warning("inference limiter: shared store unavailable: %s", reason)

    def held(self) -> dict[str, int]:
        with self._lock:
            return {"redis": self._redis_held, "memory": self._mem_held}


# -- per backend ---------------------------------------------------------------------------------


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
