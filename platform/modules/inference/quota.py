"""Monthly call quota for a provider whose key has a monthly cap (Cohere's trial key).

A counter per model and calendar month (UTC). A call is admitted while the count stays under the
cap minus a reserve kept for the demonstration day; switching `use_reserve` on (that day only) lets
calls run up to the full cap. A refused call is not counted. The counter lives in Redis so every
process shares it; when Redis cannot be reached the process falls back to its own memory counter
(it may then admit more calls than the cap: the provider's own refusal still sends the call to the
next model). After a Redis failure a breaker keeps the memory counter in use for `breaker_s`, so an
unreachable Redis costs one timeout per window, never one per call (#207). Nothing here holds a
payload or a key.
"""
import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

log = logging.getLogger("afi.inference.quota")

KEY_PREFIX = "inference:quota:"
KEY_TTL_S = 40 * 24 * 3600  # a month and some: the key dies on its own


class Counter(Protocol):
    def get(self, key: str) -> int: ...

    def incr(self, key: str) -> int: ...


class MemoryCounter:
    def __init__(self) -> None:
        self._counts: dict[str, int] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> int:
        with self._lock:
            return self._counts.get(key, 0)

    def incr(self, key: str) -> int:
        with self._lock:
            self._counts[key] = self._counts.get(key, 0) + 1
            return self._counts[key]


class RedisCounter:
    """Redis INCR with a short timeout; connects lazily on first use."""

    def __init__(self, url: str, *, socket_timeout_s: float = 0.2):
        self._url = url
        self._timeout = socket_timeout_s
        self._client = None

    def _redis(self):
        if self._client is None:
            import redis

            self._client = redis.Redis.from_url(self._url, socket_timeout=self._timeout,
                                                socket_connect_timeout=self._timeout)
        return self._client

    def get(self, key: str) -> int:
        value = self._redis().get(key)
        return int(value) if value is not None else 0

    def incr(self, key: str) -> int:
        client = self._redis()
        pipe = client.pipeline()
        pipe.incr(key)
        pipe.expire(key, KEY_TTL_S)
        count, _ = pipe.execute()
        return int(count)


class MonthlyQuota:
    def __init__(self, model_id: str, monthly_calls: int, reserve_calls: int, use_reserve: bool,
                 counter: Counter, *, now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 breaker_s: float = 30.0, clock: Callable[[], float] = time.monotonic):
        if monthly_calls < 0 or reserve_calls < 0 or breaker_s < 0:
            raise ValueError("quota figures must be non-negative")
        self.model_id = model_id
        self.monthly_calls = monthly_calls
        self.reserve_calls = reserve_calls
        self.use_reserve = use_reserve
        self._counter = counter
        self._fallback = MemoryCounter()
        self._now = now
        self._breaker_s = breaker_s
        self._clock = clock
        self._open_until = float("-inf")  # while the clock is before this, Redis is not tried

    @property
    def limit(self) -> int:
        """Calls admitted this month: the cap, less the reserve unless the reserve is in use."""
        return self.monthly_calls if self.use_reserve else max(0, self.monthly_calls - self.reserve_calls)

    def _key(self) -> str:
        return f"{KEY_PREFIX}{self.model_id}:{self._now():%Y-%m}"

    def _call(self, op: str, key: str) -> int:
        if self._clock() < self._open_until:
            return getattr(self._fallback, op)(key)
        try:
            return getattr(self._counter, op)(key)
        except Exception as error:  # noqa: BLE001 - a counter failure must not stop the call path
            self._open_until = self._clock() + self._breaker_s
            log.warning("quota counter unavailable model=%s error=%s breaker_s=%s", self.model_id,
                        type(error).__name__, self._breaker_s)
            return getattr(self._fallback, op)(key)

    def used(self) -> int:
        return self._call("get", self._key())

    def try_acquire(self) -> bool:
        """Count one call and admit it, or refuse it (uncounted) when the month's limit is reached."""
        key = self._key()
        if self._call("get", key) >= self.limit:
            return False
        return self._call("incr", key) <= self.limit
