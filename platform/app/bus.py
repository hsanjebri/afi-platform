"""Event bus wiring for the entry points (the only place that reads the settings for the bus).

In memory mode (`EVENTS_TRANSPORT=memory`) nothing changes: events stay in the publishing process. In redis
mode the global bus gets a Redis Streams transport and, for long-running roles, a consumer in the group
named after the role.

Handlers must be subscribed BEFORE `connect(..., consume=True)` or `start_consumer`: a consumer acknowledges
an event that has no handler in its process (nothing failed), so an event read before the subscription is
lost for that role.

A handler may see the same event id more than once (at-least-once delivery).
"""
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Literal

from kernel.config import Settings, get_settings
from kernel.events import bus
from kernel.events_redis import RedisStreamConsumer, RedisStreamTransport
from kernel.telemetry import get_logger

log = get_logger("app.bus")


@dataclass
class BusConnection:
    consumer: RedisStreamConsumer | None

    def close(self) -> None:
        """Stop the consumer (if any), then detach the transport. Idempotent."""
        consumer, self.consumer = self.consumer, None
        if consumer is not None:
            consumer.stop()
        bus.use_transport(None)


def consumer_name(role: str) -> str:
    return f"{role}-{socket.gethostname()}"


def attach_transport(settings: Settings | None = None) -> bool:
    s = settings or get_settings()
    if s.events_transport != "redis":
        return False
    bus.use_transport(RedisStreamTransport(s.redis_url, s.events_stream, maxlen=s.events_maxlen))
    return True


def start_consumer(
    group: str, settings: Settings | None = None, *, start_id: Literal["$", "0"] = "$"
) -> RedisStreamConsumer | None:
    s = settings or get_settings()
    if s.events_transport != "redis":
        return None
    consumer = RedisStreamConsumer(
        s.redis_url, s.events_stream, group, consumer_name(group), bus, maxlen=s.events_maxlen,
        start_id=start_id,
    )
    consumer.start()
    return consumer


def connect(role: str, *, consume: bool, settings: Settings | None = None) -> BusConnection | None:
    s = settings or get_settings()
    if not attach_transport(s):
        log.info("event bus in memory mode: events stay in this process")
        return None
    return BusConnection(start_consumer(role, s) if consume else None)


@contextmanager
def connected(role: str, *, consume: bool, settings: Settings | None = None) -> Iterator[BusConnection | None]:
    conn = connect(role, consume=consume, settings=settings)
    try:
        yield conn
    finally:
        if conn is not None:
            conn.close()
