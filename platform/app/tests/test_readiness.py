import asyncio
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app import readiness
from app.access import POLICY, PUBLIC
from app.api import app
from kernel.config import get_settings
from kernel.db import db_available
from kernel.migrations import owners, upgrade
from kernel.testing import configured_database, guarded_engine, redis_available, temporary_database
from modules.guards import service as guards_service

OK = {"inference": "ok"}


@pytest.fixture(autouse=True)
def _fresh_engine():
    engine = readiness._engine  # tests may replace the attribute; keep the cached function
    engine.cache_clear()
    yield
    engine.cache_clear()


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _all_true(monkeypatch):
    monkeypatch.setattr(readiness, "check_database", lambda: True)
    monkeypatch.setattr(readiness, "check_migrations", lambda: True)
    monkeypatch.setattr(readiness, "check_redis", lambda: True)


@pytest.fixture
def migrated_url():
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    with temporary_database() as url:
        upgrade(engine=guarded_engine(url))
        yield url


@pytest.mark.integration
def test_unmigrated_database_is_not_ready(monkeypatch):
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    monkeypatch.setattr(readiness, "check_redis", lambda: True)
    with temporary_database() as url, configured_database(url):
        result = readiness.evaluate(lambda: OK)
    assert result == {"ready": False, "failed": ["migrations"]}


@pytest.mark.integration
def test_owner_behind_head_is_not_ready(monkeypatch, migrated_url):
    monkeypatch.setattr(readiness, "check_redis", lambda: True)
    owner = owners()[1].name  # a module owner, not the kernel
    admin = guarded_engine(migrated_url)
    with admin.begin() as conn:
        conn.execute(text(f'UPDATE "{owner}".alembic_version SET version_num = \'not_the_head\''))
    with configured_database(migrated_url):
        assert readiness.evaluate(lambda: OK) == {"ready": False, "failed": ["migrations"]}


@pytest.mark.integration
@pytest.mark.redis
def test_migrated_database_with_redis_is_ready(migrated_url):
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")
    try:
        with configured_database(migrated_url):
            response = TestClient(app).get("/ready")
    finally:
        guards_service.reset_store()  # the guards store built against the temporary database must not outlive it
    assert response.status_code == 200
    assert response.json() == {"ready": True, "failed": []}


def test_module_down_is_not_ready(monkeypatch):
    _all_true(monkeypatch)
    assert readiness.evaluate(lambda: {"a": "ok", "b": "down"}) == {"ready": False, "failed": ["modules"]}


def test_degraded_and_stub_are_accepted(monkeypatch):
    _all_true(monkeypatch)
    assert readiness.evaluate(lambda: {"a": "ok", "b": "stub", "c": "degraded"}) == {"ready": True, "failed": []}


@pytest.mark.parametrize("status", ["unknown", "", "OK", None])
def test_unknown_status_fails_closed(monkeypatch, status):
    _all_true(monkeypatch)
    assert readiness.evaluate(lambda: {"a": status}) == {"ready": False, "failed": ["modules"]}
    assert not readiness.modules_acceptable({"a": status})


def test_module_health_raising_fails_closed(monkeypatch):
    _all_true(monkeypatch)

    def boom() -> dict:
        raise RuntimeError("secret-host")

    assert readiness.evaluate(boom) == {"ready": False, "failed": ["modules"]}


def test_unreachable_database_is_not_ready_within_bound(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"postgresql+psycopg://u:p@127.0.0.1:{_closed_port()}/none")
    get_settings.cache_clear()
    monkeypatch.setattr(readiness, "check_redis", lambda: True)
    try:
        started = time.monotonic()
        result = readiness.evaluate(lambda: OK)
        assert time.monotonic() - started < 6
    finally:
        get_settings.cache_clear()
    assert result["ready"] is False
    assert result["failed"][:2] == ["database", "migrations"]


def test_unreachable_redis_is_not_ready(monkeypatch):
    monkeypatch.setenv("REDIS_URL", f"redis://127.0.0.1:{_closed_port()}/0")
    get_settings.cache_clear()
    try:
        assert readiness.check_redis() is False
    finally:
        get_settings.cache_clear()


def test_ready_route_is_public_and_returns_503_without_detail(monkeypatch):
    assert POLICY[("GET", "/ready")] == PUBLIC
    secret = "postgresql://user:pw@secret-host/db"

    def boom():
        raise RuntimeError(secret)

    monkeypatch.setattr(readiness, "_engine", boom)
    monkeypatch.setattr(readiness, "check_redis", lambda: False)
    monkeypatch.setattr("app.api._readiness", readiness.Readiness(lambda: OK, cache=0))
    response = TestClient(app).get("/ready")  # no session
    assert response.status_code == 503
    assert "secret-host" not in response.text and "postgresql" not in response.text and "RuntimeError" not in response.text
    assert response.json()["ready"] is False


@pytest.mark.integration
def test_locked_version_table_is_not_ready_within_bound(monkeypatch, migrated_url):
    monkeypatch.setattr(readiness, "check_redis", lambda: True)
    locker = guarded_engine(migrated_url).connect()
    try:
        locker.execute(text("LOCK TABLE kernel.alembic_version IN ACCESS EXCLUSIVE MODE"))
        with configured_database(migrated_url):
            started = time.monotonic()
            result = readiness.evaluate(lambda: OK)
            elapsed = time.monotonic() - started
    finally:
        locker.rollback()
        locker.close()
    assert result["ready"] is False and "migrations" in result["failed"]
    assert elapsed < 4


def test_twenty_concurrent_requests_cause_one_evaluation(monkeypatch):
    _all_true(monkeypatch)
    calls: list[int] = []

    def statuses() -> dict[str, str]:
        calls.append(1)
        time.sleep(0.5)
        return OK

    r = readiness.Readiness(statuses)

    async def run():
        return await asyncio.gather(*(r.result() for _ in range(20)))

    results = asyncio.run(run())
    assert len(calls) == 1
    assert results == [{"ready": True, "failed": []}] * 20


def test_result_reused_within_cache_period_and_refreshed_after(monkeypatch):
    _all_true(monkeypatch)
    calls: list[int] = []
    now = [0.0]

    def statuses() -> dict[str, str]:
        calls.append(1)
        return OK

    r = readiness.Readiness(statuses, clock=lambda: now[0])
    assert asyncio.run(r.result())["ready"] is True
    now[0] = 1.9
    assert asyncio.run(r.result())["ready"] is True
    assert len(calls) == 1
    now[0] = 2.1
    assert asyncio.run(r.result())["ready"] is True
    assert len(calls) == 2


def test_blocking_module_health_is_not_ready_within_bound(monkeypatch):
    _all_true(monkeypatch)
    release = threading.Event()
    calls: list[int] = []

    def statuses() -> dict[str, str]:
        calls.append(1)
        release.wait(30)
        return OK

    r = readiness.Readiness(statuses)
    try:
        started = time.monotonic()
        assert asyncio.run(r.result()) == {"ready": False, "failed": ["timeout"]}
        assert time.monotonic() - started < 5.5
        assert asyncio.run(r.result()) == {"ready": False, "failed": ["timeout"]}  # joins the one in flight
        assert len(calls) == 1
    finally:
        release.set()
        r._executor.shutdown(wait=True)


def test_ready_body_is_exactly_the_contract(monkeypatch):
    def boom():
        raise RuntimeError("secret-host postgresql://u:p@secret-host/db revision abc123")

    def fresh(statuses):
        monkeypatch.setattr("app.api._readiness", readiness.Readiness(statuses, cache=0))

    client = TestClient(app)
    for name in ("check_database", "check_migrations", "check_redis"):
        monkeypatch.setattr(readiness, name, lambda: False)
    fresh(lambda: {"a": "down"})
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"ready": False, "failed": ["database", "migrations", "redis", "modules"]}
    assert set(response.json()) == {"ready", "failed"}
    assert set(response.json()["failed"]) <= set(readiness.FAILURE_NAMES)

    # real checks raising errors that carry secrets: the body still holds names only
    monkeypatch.undo()
    monkeypatch.setattr(readiness, "_engine", boom)
    monkeypatch.setattr(readiness, "_heads", boom)
    monkeypatch.setattr(readiness.redis.Redis, "from_url", staticmethod(boom))
    fresh(boom)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"ready": False, "failed": ["database", "migrations", "redis", "modules"]}
    assert "secret-host" not in response.text and "postgresql" not in response.text and "abc123" not in response.text

    monkeypatch.undo()
    _all_true(monkeypatch)
    fresh(lambda: OK)
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"ready": True, "failed": []}
    assert set(response.json()) == {"ready", "failed"}


@pytest.fixture
def silent_redis():
    """Accepts connections and never answers."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(8)
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept():
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                held.append(listener.accept()[0])
            except OSError:
                pass

    threading.Thread(target=accept, daemon=True).start()
    yield listener.getsockname()[1]
    stop.set()
    for conn in held:
        conn.close()
    listener.close()


def test_silent_redis_is_not_ready_within_bound(monkeypatch, silent_redis):
    monkeypatch.setenv("REDIS_URL", f"redis://127.0.0.1:{silent_redis}/0")
    get_settings.cache_clear()
    outcome: list[bool] = []
    worker = threading.Thread(target=lambda: outcome.append(readiness.check_redis()), daemon=True)
    try:
        started = time.monotonic()
        worker.start()
        worker.join(5)  # a missing socket timeout would never come back
        elapsed = time.monotonic() - started
    finally:
        get_settings.cache_clear()
    assert not worker.is_alive(), "the Redis check did not return"
    assert outcome == [False]
    assert elapsed < 3


@pytest.mark.integration
def test_slow_statement_is_cut_by_the_statement_timeout_alone(migrated_url):
    with configured_database(migrated_url):
        started = time.monotonic()
        with pytest.raises(Exception) as caught:
            with readiness._engine().connect() as conn:  # no lock anywhere: only the statement timeout can trip
                conn.execute(text("SELECT pg_sleep(10)"))
        elapsed = time.monotonic() - started
    assert "statement timeout" in str(caught.value) and "lock timeout" not in str(caught.value)
    assert 1.5 < elapsed < 4


@pytest.mark.integration
def test_lock_wait_is_cut_by_the_lock_timeout_alone(migrated_url):
    locker = guarded_engine(migrated_url).connect()
    try:
        locker.execute(text("LOCK TABLE kernel.alembic_version IN ACCESS EXCLUSIVE MODE"))
        with configured_database(migrated_url):
            started = time.monotonic()
            with pytest.raises(Exception) as caught:
                with readiness._engine().connect() as conn:  # a lock wait is not a slow statement
                    conn.execute(text("SELECT version_num FROM kernel.alembic_version"))
            elapsed = time.monotonic() - started
    finally:
        locker.rollback()
        locker.close()
    assert "lock timeout" in str(caught.value) and "statement timeout" not in str(caught.value)
    assert 0.8 < elapsed < 1.8  # before the 2 s statement timeout could act
