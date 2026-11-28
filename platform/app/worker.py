"""Celery worker entry point: `celery -A app.worker worker -B` (run from platform/; -B runs the
daily schedule in the same process, fine for one worker).

The worker attaches the Redis transport on `worker_init` (so its events reach the API and the other roles),
subscribes its logging handler and starts its consumer on `worker_ready`, and stops both on
`worker_shutdown`. A handler in the worker may see the same event more than once (at-least-once delivery).
"""
from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_init, worker_ready, worker_shutdown

from app import bus as event_bus
from kernel.config import get_settings
from kernel.events import Event, bus
from kernel.events_redis import RedisStreamConsumer
from kernel.telemetry import get_logger

log = get_logger("app.worker")

celery = Celery("afi_platform", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery.conf.timezone = "Africa/Tunis"
celery.conf.beat_schedule = {
    "rassed-daily-alerts": {"task": "proc_contracts.daily_alerts", "schedule": crontab(hour=7, minute=0)},
}

_consumer: RedisStreamConsumer | None = None


def log_received_event(event: Event) -> None:
    """The worker's only event handler: names the event, never its payload."""
    log.info("event received: %s %s from %s", event.name, event.id, event.source)


@worker_init.connect
def attach_event_transport(**_) -> None:
    event_bus.attach_transport()


@worker_ready.connect
def start_event_consumer(**_) -> None:
    global _consumer
    if _consumer is not None:
        return
    bus.subscribe("*", log_received_event)  # subscribe before consuming
    _consumer = event_bus.start_consumer("worker")
    if _consumer is None:  # memory mode: nothing to consume
        bus.unsubscribe("*", log_received_event)


@worker_shutdown.connect
def stop_event_consumer(**_) -> None:
    global _consumer
    consumer, _consumer = _consumer, None
    if consumer is not None:
        consumer.stop()
        bus.unsubscribe("*", log_received_event)
    bus.use_transport(None)


@celery.task(name="platform.ping")
def ping() -> str:
    """Liveness check: `celery -A app.worker call platform.ping`."""
    return "pong"


@celery.task(name="proc_contracts.daily_alerts")
def daily_alerts() -> dict:
    """Store today's alerts (proc_contracts.sync_alerts): new alerts, level changes and resolutions,
    with history. Only new alerts and level changes are published on the event bus
    (proc_contracts.alert_raised).

    Then, once the sync is committed, one Telegram message per audience role for each new alert or level
    change (proc_contracts.notify_alerts, #47): internal information to AFI staff that decides nothing (BF18).
    A notification failure is logged and never undoes or blocks the sync."""
    from modules.proc_contracts.contract import notify_alerts, sync_alerts
    report = sync_alerts()
    summary = report.model_dump(mode="json")
    try:
        summary["notifications"] = notify_alerts(report.as_of).model_dump(mode="json")
    except Exception as e:  # class name only: messages can carry URLs or connection strings
        log.warning("alert notifications failed: %s", type(e).__name__)
        summary["notifications"] = None
    return summary
