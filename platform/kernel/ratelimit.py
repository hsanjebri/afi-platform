"""Shared fixed-window rate limiter: 60 s windows aligned on the epoch. A limiter that cannot answer refuses.

The widget and the public integrator API share this implementation: one window definition, one fail-closed rule,
one `retry_after` computed by code. Kernel code depends on no module.
"""
import math
import threading
from collections.abc import Callable
from dataclasses import dataclass

import redis

WINDOW_SECONDS = 60
_KEY_TTL_SECONDS = 120
_TIMEOUT_SECONDS = 1.0


class RateLimitUnavailable(RuntimeError):
    """The limiter could not answer (Redis down): the caller refuses the request (fail closed)."""


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    retry_after: int | None = None


def _window(now: float) -> tuple[int, int]:
    """(window start, seconds to the window end, at least 1)."""
    start = int(now // WINDOW_SECONDS) * WINDOW_SECONDS
    return start, max(1, math.ceil(start + WINDOW_SECONDS - now))


def _decide(count: int, limit: int, retry_after: int) -> RateDecision:
    return RateDecision(allowed=True) if count <= limit else RateDecision(allowed=False, retry_after=retry_after)


class MemoryLimiter:
    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._counts: dict[tuple[str, int], int] = {}

    def hit(self, bucket: str, limit: int) -> RateDecision:
        start, retry_after = _window(self._clock())
        with self._lock:
            self._counts = {k: v for k, v in self._counts.items() if k[1] >= start}
            count = self._counts.get((bucket, start), 0) + 1
            self._counts[(bucket, start)] = count
        return _decide(count, limit, retry_after)


class RedisLimiter:
    def __init__(self, url: str, clock: Callable[[], float], prefix: str = "afi:rate:v1:") -> None:
        self._clock = clock
        self._prefix = prefix
        self._client = redis.Redis.from_url(
            url, decode_responses=True, socket_timeout=_TIMEOUT_SECONDS, socket_connect_timeout=_TIMEOUT_SECONDS
        )

    def hit(self, bucket: str, limit: int) -> RateDecision:
        start, retry_after = _window(self._clock())
        key = f"{self._prefix}{bucket}:{start}"
        try:
            pipe = self._client.pipeline(transaction=True)
            pipe.incr(key)
            pipe.expire(key, _KEY_TTL_SECONDS)
            count = int(pipe.execute()[0])
        except redis.exceptions.RedisError as exc:
            raise RateLimitUnavailable("rate limiter unavailable") from exc
        return _decide(count, limit, retry_after)
