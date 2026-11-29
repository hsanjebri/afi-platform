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
from modules.dalila_learning.settings import get_learning_settings
from modules.insights.contract import CAPTURED_EVENTS
from modules.proc_watch.settings import get_watch_settings

log = get_logger("app.worker")

celery = Celery("afi_platform", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery.conf.timezone = "Africa/Tunis"
celery.conf.beat_schedule = {
    "rassed-daily-alerts": {"task": "proc_contracts.daily_alerts", "schedule": crontab(hour=7, minute=0)},
    "insights-nightly-summaries": {"task": "insights.nightly_summaries", "schedule": crontab(hour=2, minute=30)},
    "rassed-daily-watch": {"task": "proc_watch.daily_run", "schedule": crontab(hour=6, minute=30)},
    "dalila-sources-daily": {"task": "dalila_sources.read_sources", "schedule": crontab(hour=5, minute=0)},
}

_consumer: RedisStreamConsumer | None = None


def log_received_event(event: Event) -> None:
    """The worker's only event handler: names the event, never its payload."""
    log.info("event received: %s %s from %s", event.name, event.id, event.source)


def capture_insight(event: Event) -> None:
    """Stores the allowlisted projection of a captured event. An unavailable store propagates, so the
    consumer leaves the event pending and it is delivered again."""
    from modules.insights.contract import capture
    capture(event)


def _unsubscribe_insights() -> None:
    for name in CAPTURED_EVENTS:
        bus.unsubscribe(name, capture_insight)


@worker_init.connect
def attach_event_transport(**_) -> None:
    event_bus.attach_transport()


@worker_ready.connect
def start_event_consumer(**_) -> None:
    global _consumer
    if _consumer is not None:
        return
    bus.subscribe("*", log_received_event)  # subscribe before consuming
    for name in CAPTURED_EVENTS:
        bus.subscribe(name, capture_insight)
    # the group starts at the stream start: event-id deduplication makes the replay safe
    _consumer = event_bus.start_consumer("worker", start_id="0")
    if _consumer is None:  # memory mode: nothing to consume
        bus.unsubscribe("*", log_received_event)
        _unsubscribe_insights()


@worker_shutdown.connect
def stop_event_consumer(**_) -> None:
    global _consumer
    consumer, _consumer = _consumer, None
    if consumer is not None:
        consumer.stop()
        bus.unsubscribe("*", log_received_event)
        _unsubscribe_insights()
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
    A notification failure is logged and never undoes or blocks the sync.

    Last, the morning briefing is enqueued with the sync's as_of (#88): it reads the same day's changes and
    never runs before the sync. Its own failure leaves the sync result unchanged."""
    from modules.proc_contracts.contract import notify_alerts, sync_alerts
    report = sync_alerts()
    summary = report.model_dump(mode="json")
    try:
        summary["notifications"] = notify_alerts(report.as_of).model_dump(mode="json")
    except Exception as e:  # class name only: messages can carry URLs or connection strings
        log.warning("alert notifications failed: %s", type(e).__name__)
        summary["notifications"] = None
    try:
        morning_briefing.delay(report.as_of.isoformat())
        summary["morning_briefing"] = "enqueued"
    except Exception as e:  # the sync result never changes: the briefing is a second, independent step
        log.warning("morning briefing not enqueued: %s", type(e).__name__)
        summary["morning_briefing"] = None
    return summary


@celery.task(name="proc_assistant.morning_briefing")
def morning_briefing(as_of: str) -> dict:
    """The 60-second morning briefing for the Director General (#88): facts from the day's alerts and risks,
    spoken at internal level, sent to the `director_general` role. Internal information that decides nothing
    (BF18). Returns counts and statuses only: never the text, never the audio. No autoretry: a redelivery would
    send it twice."""
    from datetime import date
    from modules.proc_assistant.contract import run_morning_briefing
    return run_morning_briefing(date.fromisoformat(as_of)).model_dump(mode="json")


@celery.task(name="insights.nightly_summaries")
def nightly_summaries() -> dict:
    """Rebuild the daily summaries of the last complete days (Tunis wall clock, never AS_OF), idempotently."""
    from modules.insights.contract import rebuild_recent_summaries
    return rebuild_recent_summaries().model_dump(mode="json")


_watch = get_watch_settings()


@celery.task(name="proc_watch.daily_run",
             soft_time_limit=_watch.run_seconds + _watch.fetch_seconds + 30,
             time_limit=_watch.run_seconds + _watch.fetch_seconds + 60)
def daily_watch() -> dict:
    """Read the regulatory portal listing and store new items as pending (proc_watch.run_watch). Off by
    default: a disabled watch returns a `disabled` report without any network access. Nothing is imported
    into the legal corpus and nothing is confirmed: a person decides on each item."""
    from modules.proc_watch.contract import run_watch
    return run_watch().model_dump(mode="json")


@celery.task(name="dalila_sources.read_sources")
def read_sources() -> dict:
    """Read the configured public web sources once (dalila_sources.run_sources): the report carries counts and
    identifiers, never page text. A flagged page waits for a person (BF18)."""
    from modules.dalila_sources.contract import run_sources
    return run_sources("schedule").model_dump(mode="json")


_learning = get_learning_settings()
# read once at start: changing DALILA_LEARNING_HOUR or _MINUTE needs a worker restart
celery.conf.beat_schedule["dalila-learning-night"] = {
    "task": "dalila_learning.night_run", "schedule": crontab(hour=_learning.hour, minute=_learning.minute),
}


@celery.task(name="dalila_learning.night_run")
def learning_night_run() -> dict:
    """The learning loop's night (#35): synonyms visitors resolved become understood, behind the automatic checks
    and the Dalila evaluation set. Safe to run twice; without a working evaluator nothing is published and the
    next call retries. The report holds counts and dates, never a term."""
    from app.learning.probe import DalilaMappingProbe
    from modules.dalila_learning.contract import run_night
    return run_night(evaluator=DalilaMappingProbe.from_sets()).model_dump(mode="json")
