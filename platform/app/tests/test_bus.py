import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest

from app.bus import connect, connected, consumer_name
from kernel.config import Settings, get_settings
from kernel.events import Event, EventBus, bus, encode_event
from kernel.events_redis import RedisStreamConsumer, RedisStreamTransport
from kernel.testing import redis_available, temporary_stream

PLATFORM_DIR = Path(__file__).resolve().parents[2]
ARABIC = "تنبيه تجريبي"


def _skip_without_redis():
    if not redis_available():
        pytest.skip("Redis not reachable (docker compose up -d redis)")


@pytest.fixture(autouse=True)
def _bus_detached():
    yield
    bus.use_transport(None)


def test_memory_mode_leaves_bus_local():
    assert connect("api", consume=True, settings=Settings(events_transport="memory")) is None
    assert bus.transport is None


def test_consumer_name_is_stable():
    assert consumer_name("worker") == consumer_name("worker")
    assert consumer_name("worker").startswith("worker-")


def test_unreachable_redis_does_not_break_the_process():
    s = Settings(events_transport="redis", redis_url="redis://127.0.0.1:1/0",
                 events_stream=f"afi_test:events:{uuid4().hex}")
    t0 = time.monotonic()
    conn = connect("api", consume=True, settings=s)
    assert time.monotonic() - t0 < 5
    assert conn is not None
    try:
        assert bus.transport is not None
        assert bus.publish(Event("platform.test_ping", {"n": 1}, "platform")) == 0
    finally:
        consumer = conn.consumer
        t0 = time.monotonic()
        conn.close()
        assert time.monotonic() - t0 < 5
    assert bus.transport is None
    assert consumer is not None and not consumer.running
    conn.close()  # second close is a no-op
    assert bus.transport is None


def test_connected_closes_on_error():
    s = Settings(events_transport="redis", redis_url="redis://127.0.0.1:1/0",
                 events_stream=f"afi_test:events:{uuid4().hex}")
    with pytest.raises(RuntimeError):
        with connected("cli", consume=False, settings=s):
            assert bus.transport is not None
            raise RuntimeError("boom")
    assert bus.transport is None


def _child_env(url: str, stream: str) -> dict:
    return os.environ | {"REDIS_URL": url, "EVENTS_TRANSPORT": "redis", "EVENTS_STREAM": stream}


PUBLISH_SCRIPT = """
from app.bus import connect
from kernel.events import Event, bus
conn = connect("cli", consume=False)
e = Event("platform.test_ping", {"n": 1, "text": "تنبيه تجريبي"}, "platform")
bus.publish(e)
conn.close()
print(e.id)
"""

SUBSCRIBE_SCRIPT = """
import sys, time
from app.bus import connect
from kernel.events import bus
got = []
bus.subscribe("platform.test_ping", lambda e: got.append(e.id))
conn = connect("worker", consume=True)
print("READY", flush=True)
end = time.monotonic() + 20
while not got and time.monotonic() < end:
    time.sleep(0.05)
if not got:
    sys.exit(1)
print(got[0], flush=True)
conn.close()
"""


@pytest.mark.redis
def test_event_published_in_another_process_reaches_this_one():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream(url) as stream:
        local = EventBus()
        received: list[Event] = []
        local.subscribe("platform.test_ping", received.append)
        consumer = RedisStreamConsumer(url, stream, f"g-{uuid4().hex[:8]}-api", "c1", local)
        consumer.ensure_group()
        proc = subprocess.run([sys.executable, "-u", "-c", PUBLISH_SCRIPT], cwd=PLATFORM_DIR,
                              env=_child_env(url, stream), capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stderr[-500:]
        event_id = proc.stdout.strip().splitlines()[-1]
        deadline = time.monotonic() + 15
        while not received and time.monotonic() < deadline:
            consumer.poll_once(block_ms=200)
        assert len(received) == 1
        e = received[0]
        assert (e.id, e.name, e.source) == (event_id, "platform.test_ping", "platform")
        assert e.payload == {"n": 1, "text": ARABIC}


@pytest.mark.redis
def test_subscriber_in_another_process_receives_event_published_here():
    _skip_without_redis()
    url = get_settings().redis_url
    with temporary_stream(url) as stream:
        proc = subprocess.Popen([sys.executable, "-u", "-c", SUBSCRIBE_SCRIPT], cwd=PLATFORM_DIR,
                                env=_child_env(url, stream), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True)
        try:
            ready: list[str] = []

            def read_ready():
                for line in proc.stdout:
                    if line.strip() == "READY":
                        ready.append(line)
                        return

            reader = threading.Thread(target=read_ready, daemon=True)
            reader.start()
            reader.join(10)
            assert ready, "child did not print READY within 10 s"
            event = Event("platform.test_ping", {"n": 2}, "platform")
            RedisStreamTransport(url, stream).send(encode_event(event))
            assert proc.wait(timeout=30) == 0
            assert proc.stdout.readline().strip() == event.id
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
