"""Readiness of the API: database, migrations at head, Redis and module health, all bounded in time.

One evaluation runs on a single worker thread; concurrent requests share it and a result is reused briefly,
so a flood of probes never multiplies database work. The answer carries names from a fixed set, never detail.
"""
import asyncio
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

import redis
from kernel import migrations
from kernel.config import get_settings

ACCEPTED_STATUSES = frozenset({"ok", "stub", "degraded"})
READY_TIMEOUT_S = 5.0
READY_CACHE_S = 2.0
FAILURE_NAMES = ("database", "migrations", "redis", "modules", "timeout")
_REDIS_TIMEOUT_S = 1.0


@lru_cache
def _engine() -> Engine:
    """Own short-lived connections: no pool, 2 s to connect, 2 s per statement, 1 s per lock wait."""
    return create_engine(
        get_settings().database_url, poolclass=NullPool,
        connect_args={"connect_timeout": 2, "options": "-c statement_timeout=2000 -c lock_timeout=1000"},
    )


@lru_cache
def _heads() -> dict[str, str]:
    return migrations.heads()


def check_database() -> bool:
    try:
        with _engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def check_migrations() -> bool:
    try:
        return migrations.current(engine=_engine()) == _heads()
    except Exception:
        return False


def check_redis() -> bool:
    client = None
    try:
        client = redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=_REDIS_TIMEOUT_S,
                                      socket_timeout=_REDIS_TIMEOUT_S)
        return bool(client.ping())
    except Exception:
        return False
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def modules_acceptable(statuses: dict[str, str]) -> bool:
    """`down` and any unknown status fail closed."""
    return all(status in ACCEPTED_STATUSES for status in statuses.values())


def _modules_ok(statuses_fn: Callable[[], dict[str, str]]) -> bool:
    try:
        return modules_acceptable(statuses_fn())
    except Exception:
        return False


def evaluate(statuses_fn: Callable[[], dict[str, str]]) -> dict:
    failed: list[str] = []
    if check_database():
        if not check_migrations():
            failed.append("migrations")
    else:
        failed += ["database", "migrations"]  # no query for migrations when the database is out of reach
    if not check_redis():
        failed.append("redis")
    if not _modules_ok(statuses_fn):
        failed.append("modules")
    return {"ready": not failed, "failed": failed}


class Readiness:
    """Single flight evaluation on one worker thread, cached briefly, awaited for a bounded time."""

    def __init__(self, statuses_fn: Callable[[], dict[str, str]], *, clock: Callable[[], float] = time.monotonic,
                 timeout: float = READY_TIMEOUT_S, cache: float = READY_CACHE_S):
        self._statuses_fn = statuses_fn
        self._clock = clock
        self._timeout = timeout
        self._cache = cache
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="readiness")
        self._lock = threading.RLock()
        self._inflight: Future | None = None
        self._last: tuple[float, dict] | None = None

    def _finished(self, future: Future) -> None:
        with self._lock:
            if future.cancelled() or future.exception() is not None:
                self._last = None
            else:
                self._last = (self._clock(), future.result())
            if self._inflight is future:
                self._inflight = None

    async def result(self) -> dict:
        with self._lock:
            if self._last is not None and self._clock() - self._last[0] < self._cache:
                return dict(self._last[1])
            future = self._inflight
            if future is None:
                future = self._inflight = self._executor.submit(evaluate, self._statuses_fn)
                future.add_done_callback(self._finished)
        try:
            return dict(await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(future)), self._timeout))
        except TimeoutError:
            return {"ready": False, "failed": ["timeout"]}
        except Exception:
            return {"ready": False, "failed": ["modules"]}
