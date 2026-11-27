"""API, voice and CLI wiring of the event bus (synthetic events only)."""
import threading
import time
from uuid import uuid4

import pytest
import redis
from fastapi.testclient import TestClient

from app import cli
from app.api import app as api_app
from app.voice import app as voice_app
from kernel.config import get_settings
from kernel.events import Event, EventBus, bus, encode_event
from kernel.events_redis import RedisStreamConsumer, RedisStreamTransport
from kernel.testing import redis_available, temporary_stream


def _skip_without_redis() -> None:
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")


@pytest.fixture
def redis_env(monkeypatch):
    """Redis mode on a temporary stream; yields (url, stream)."""
    url = get_settings().redis_url
    with temporary_stream(url) as stream:
        monkeypatch.setenv("REDIS_URL", url)
        monkeypatch.setenv("EVENTS_TRANSPORT", "redis")
        monkeypatch.setenv("EVENTS_STREAM", stream)
        get_settings.cache_clear()
        try:
            yield url, stream
        finally:
            monkeypatch.undo()
            get_settings.cache_clear()


@pytest.fixture
def unreachable_env(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6999/0")
    monkeypatch.setenv("EVENTS_TRANSPORT", "redis")
    monkeypatch.setenv("EVENTS_STREAM", f"afi_test:unreachable:{uuid4().hex}")
    get_settings.cache_clear()
    try:
        yield
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def _pending(url: str, stream: str, group: str) -> int:
    client = redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
    try:
        groups = {g["name"].decode() if isinstance(g["name"], bytes) else g["name"]: g
                  for g in client.xinfo_groups(stream)}
        assert group in groups
        return groups[group]["pending"]
    finally:
        client.close()


def _wait(predicate, timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


@pytest.mark.parametrize("app", [api_app, voice_app], ids=["api", "voice"])
def test_lifespan_memory_mode(app):
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert bus.transport is None
    assert bus.transport is None


@pytest.mark.parametrize("app", [api_app, voice_app], ids=["api", "voice"])
def test_lifespan_starts_with_unreachable_redis(app, unreachable_env):
    started = time.monotonic()
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert bus.transport is not None  # attached; sends fail softly
    assert time.monotonic() - started < 15
    assert bus.transport is None


def test_cli_completes_with_unreachable_redis(unreachable_env, monkeypatch, capsys):
    from modules.proc_contracts import contract

    def fake_record_event(_event):
        bus.publish(Event("proc_contracts.step_recorded", {"lot_id": "synthetic-1"}, "proc_contracts"))
        raise contract.EventRejected("synthetic refusal")

    monkeypatch.setattr(contract, "record_event", fake_record_event)
    started = time.monotonic()
    code = cli.main(["record-step", "synthetic-1", "evaluation_report", "2026-11-27", "--by", "tester", "--confirm"])
    assert code == 2
    assert time.monotonic() - started < 15
    assert bus.transport is None


@pytest.mark.redis
@pytest.mark.parametrize("app,role", [(api_app, "api"), (voice_app, "voice")], ids=["api", "voice"])
def test_lifespan_consumes_and_cleans_up(app, role, redis_env):
    _skip_without_redis()
    url, stream = redis_env
    seen: list[Event] = []
    received = threading.Event()

    def handler(event: Event) -> None:
        seen.append(event)
        received.set()

    bus.subscribe("platform.test_ping", handler)
    try:
        with TestClient(app):
            assert bus.transport is not None
            sender = RedisStreamTransport(url, stream)
            sender.send(encode_event(Event("platform.test_ping", {"n": 1}, "test")))
            assert received.wait(10)
    finally:
        bus.unsubscribe("platform.test_ping", handler)
    assert bus.transport is None
    assert seen and seen[0].payload == {"n": 1}
    assert _wait(lambda: _pending(url, stream, role) == 0)


@pytest.mark.redis
def test_cli_publishes_to_redis(redis_env, monkeypatch):
    _skip_without_redis()
    url, stream = redis_env
    from modules.proc_contracts import contract

    def fake_record_event(_event):
        bus.publish(Event("proc_contracts.step_recorded", {"lot_id": "synthetic-1"}, "proc_contracts"))
        raise contract.EventRejected("synthetic refusal")

    monkeypatch.setattr(contract, "record_event", fake_record_event)

    probe_bus = EventBus()
    seen: list[Event] = []
    probe_bus.subscribe("proc_contracts.step_recorded", seen.append)
    group = f"g-{uuid4().hex[:8]}-cli"
    probe = RedisStreamConsumer(url, stream, group, f"{group}-c", probe_bus, block_ms=200)
    probe.ensure_group()
    try:
        code = cli.main(["record-step", "synthetic-1", "evaluation_report", "2026-11-27", "--by", "tester",
                         "--confirm"])
        assert code == 2
        assert bus.transport is None
        assert _wait(lambda: probe.poll_once(block_ms=200) > 0 or bool(seen), 10)
    finally:
        probe.stop()
    assert len(seen) == 1 and seen[0].payload == {"lot_id": "synthetic-1"}
