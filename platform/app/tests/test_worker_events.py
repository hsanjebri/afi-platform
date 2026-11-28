import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest
from celery.signals import worker_init, worker_ready, worker_shutdown

import app.worker as worker
from kernel.config import get_settings
from kernel.events import Event, EventBus, bus, encode_event
from kernel.events_redis import RedisStreamConsumer, RedisStreamTransport
from kernel.testing import redis_available, temporary_stream
from modules.insights import contract as insights
from modules.insights.contract import CAPTURED_EVENTS, CapturedEvent

PLATFORM_DIR = Path(__file__).resolve().parents[2]


def _skip_without_redis():
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")


class _NoDbStore:
    """A list-backed capture store: no test here writes a database."""

    def __init__(self) -> None:
        self.events: list[CapturedEvent] = []

    def insert_event(self, captured: CapturedEvent) -> bool:
        if any(e.event_id == captured.event_id for e in self.events):
            return False
        self.events.append(captured)
        return True


def _restore_bus():
    worker.stop_event_consumer()  # idempotent: stops the consumer, unsubscribes the handlers, detaches
    bus.unsubscribe("*", worker.log_received_event)
    for name in CAPTURED_EVENTS:
        bus.unsubscribe(name, worker.capture_insight)
    bus.use_transport(None)


@pytest.fixture(autouse=True)
def store():
    with insights.capture_store(_NoDbStore()) as installed:
        yield installed
        _restore_bus()


CHILD_SCRIPT = """
import json
from celery.signals import worker_init
import app.worker
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.tests.helpers import lot

# synthetic lots: one J120 passed 30 days ago (escalation), one J120 today (due)
repo = InMemoryRepository([
    lot(1, "approved_waiting_signature", opening=-30 - 121, board_date=-60),
    lot(2, "under_evaluation", opening=-121, sent_for_evaluation=-110),
])
service.repository = lambda: repo
worker_init.send(sender=app.worker.celery)
print(json.dumps(app.worker.daily_alerts.run()), flush=True)
"""


@pytest.mark.redis
def test_worker_alerts_reach_another_process():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream() as stream:
        parent_bus = EventBus()
        received: list[Event] = []
        both = threading.Event()

        def handler(event: Event) -> None:
            received.append(event)
            if len(received) >= 2:
                both.set()

        parent_bus.subscribe("proc_contracts.alert_raised", handler)  # subscribe before consuming
        consumer = RedisStreamConsumer(url, stream, f"g-{uuid4().hex[:8]}-api", "api-test", parent_bus)
        consumer.start()  # the group exists when start returns, so nothing published later is missed
        try:
            env = os.environ | {"REDIS_URL": url, "EVENTS_TRANSPORT": "redis", "EVENTS_STREAM": stream,
                                "AS_OF": "2026-11-27"}  # the synthetic lots are dated from this day
            done = subprocess.run(
                [sys.executable, "-c", CHILD_SCRIPT], cwd=PLATFORM_DIR, env=env,
                capture_output=True, text=True, timeout=60,
            )
            assert done.returncode == 0, done.stderr[-2000:]
            summary = json.loads(done.stdout.strip().splitlines()[-1])
            assert (summary["raised"], summary["published"]) == (2, 2)
            assert summary["by_level"] == {"escalation": 1, "due": 1}
            assert both.wait(15), f"parent received {len(received)} of 2 events"
        finally:
            assert consumer.stop()
        assert len(received) == 2
        assert sorted(e.payload["lot_id"] for e in received) == ["1", "2"]
        assert {e.payload["change"] for e in received} == {"raised"}
        assert {e.source for e in received} == {"proc_contracts"}
        assert {e.name for e in received} == {"proc_contracts.alert_raised"}


def test_worker_signals_attach_start_and_stop_the_bus(monkeypatch):
    monkeypatch.setenv("EVENTS_TRANSPORT", "redis")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setenv("EVENTS_STREAM", f"afi_test:events:{uuid4().hex}")
    get_settings.cache_clear()
    try:
        assert bus.transport is None
        worker_init.send(sender=worker.celery)
        assert isinstance(bus.transport, RedisStreamTransport)

        t0 = time.monotonic()
        worker_ready.send(sender=None)
        assert time.monotonic() - t0 < 3
        assert worker._consumer is not None and worker._consumer.running
        assert worker.log_received_event in bus._handlers["*"]
        started = worker._consumer
        worker_ready.send(sender=None)  # a second call is a no-op
        assert worker._consumer is started
        assert bus._handlers["*"].count(worker.log_received_event) == 1

        t0 = time.monotonic()
        worker_shutdown.send(sender=None)
        assert time.monotonic() - t0 < 5
        assert not started.running
        assert worker._consumer is None
        assert worker.log_received_event not in bus._handlers["*"]
        assert bus.transport is None
    finally:
        _restore_bus()
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.redis
def test_worker_consumer_logs_a_real_event(monkeypatch, caplog, store):
    _skip_without_redis()
    marker = "SYNTH-MARKER-4c1e"
    with temporary_stream() as stream:
        monkeypatch.setenv("EVENTS_TRANSPORT", "redis")
        monkeypatch.setenv("EVENTS_STREAM", stream)
        get_settings.cache_clear()
        seen = threading.Event()
        received: list[Event] = []
        original = worker.log_received_event

        def spy(event: Event) -> None:
            original(event)
            received.append(event)
            seen.set()

        try:
            worker_init.send(sender=worker.celery)
            monkeypatch.setattr(worker, "log_received_event", spy)  # subscribed by worker_ready
            with caplog.at_level(logging.INFO, logger="afi"):
                worker_ready.send(sender=None)  # the group exists when this returns
                started = worker._consumer
                assert started is not None and started.running
                sender = RedisStreamTransport(get_settings().redis_url, stream)
                event = Event("proc_contracts.alert_raised", {"note": marker}, "proc_contracts")
                sender.send(encode_event(event))
                assert seen.wait(15), "the worker consumer did not deliver the event"
            assert [e.id for e in received] == [event.id]
            assert [c.event_id for c in store.events] == [event.id]
            assert marker not in store.events[0].model_dump_json()
            text = caplog.text
            assert event.name in text and event.id in text and "proc_contracts" in text
            assert marker not in text

            worker_shutdown.send(sender=None)
            assert not started.running
            assert worker._consumer is None
            assert spy not in bus._handlers["*"]
            assert bus.transport is None
        finally:
            _restore_bus()
            monkeypatch.undo()
            get_settings.cache_clear()


def test_worker_signals_in_memory_mode():
    assert get_settings().events_transport == "memory"
    worker_init.send(sender=worker.celery)
    assert bus.transport is None
    worker_ready.send(sender=None)
    assert worker._consumer is None
    assert worker.log_received_event not in bus._handlers["*"]
    worker_shutdown.send(sender=None)
    assert bus.transport is None
    assert worker.log_received_event not in bus._handlers["*"]


def test_no_alert_publishes_nothing(monkeypatch):
    from modules.proc_contracts import service
    from modules.proc_contracts.adapters.memory import InMemoryRepository
    monkeypatch.setattr(service, "repository", lambda: InMemoryRepository([]))
    seen: list[Event] = []
    bus.subscribe("*", seen.append)
    try:
        summary = worker.daily_alerts.run()
    finally:
        bus.unsubscribe("*", seen.append)
    assert (summary["active"], summary["published"], summary["by_level"]) == (0, 0, {})
    assert seen == []


def test_received_event_log_has_no_payload(caplog):
    event = Event("proc_contracts.alert_raised", {"lot_id": "synthetic-1"}, "proc_contracts")
    with caplog.at_level(logging.INFO, logger="afi"):
        worker.log_received_event(event)
    text = caplog.text
    assert event.name in text and event.id in text and "proc_contracts" in text
    assert "synthetic-1" not in text
