"""Celery worker entry point: `celery -A app.worker worker -B` (run from platform/; -B runs the
schedule in the same process, fine for one worker).

The worker attaches the Redis transport on `worker_init` (so its events reach the API and the other roles),
subscribes its logging handler and starts its consumer on `worker_ready`, and stops both on
`worker_shutdown`. A handler in the worker may see the same event more than once (at-least-once delivery).
"""
import time
from contextlib import ExitStack

from celery import Celery
from celery.schedules import crontab
from celery.signals import (
    before_task_publish,
    setup_logging,
    task_postrun,
    task_prerun,
    worker_init,
    worker_process_init,
    worker_ready,
    worker_shutdown,
)
from opentelemetry.trace import SpanKind

from app import bus as event_bus
from kernel.config import get_settings
from kernel.events import Event, bus
from kernel.events_redis import RedisStreamConsumer
from kernel.telemetry import (
    capture,
    configure_logging,
    configure_telemetry,
    current_request_id,
    get_logger,
    operation_span,
    record_measure,
    restored,
)
from modules.dalila_learning.contract import night_schedule
from modules.insights.contract import CAPTURED_EVENTS
from modules.proc_watch.settings import get_watch_settings

log = get_logger("app.worker")

_learning_hour, _learning_minute = night_schedule()

celery = Celery("afi_platform", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery.conf.timezone = "Africa/Tunis"
celery.conf.worker_redirect_stdouts = False  # the JSON handler owns the output: no stdout capture into logs
celery.conf.beat_schedule = {
    "rassed-daily-alerts": {"task": "proc_contracts.daily_alerts", "schedule": crontab(hour=7, minute=0)},
    "insights-nightly-summaries": {"task": "insights.nightly_summaries", "schedule": crontab(hour=2, minute=30)},
    "rassed-daily-watch": {"task": "proc_watch.daily_run", "schedule": crontab(hour=6, minute=30)},
    "inference-recordings-purge": {"task": "inference.purge_recordings", "schedule": crontab(hour=3, minute=15)},
    "dalila-sources-daily": {"task": "dalila_sources.read_sources", "schedule": crontab(hour=5, minute=0)},
    # after the 07:00 alerts, so the brief counts the alerts of the day
    "rassed-weekly-brief": {"task": "proc_drafts.weekly_brief",
                            "schedule": crontab(day_of_week="mon", hour=7, minute=30)},
    "dalila-learning-nightly": {
        "task": "dalila_learning.night_run", "schedule": crontab(hour=_learning_hour, minute=_learning_minute),
    },
    # after the 02:30 nightly summaries (which rebuild the last 7 days) and offset from the Rassed brief at 07:30
    "dalila-weekly-brief": {"task": "proc_drafts.dalila_weekly_brief",
                            "schedule": crontab(day_of_week="mon", hour=7, minute=45)},
}

TRACE_EXPORT_TASK = "inference.export_traces"
TRACE_EXPORT_EVERY_S = 60.0


def trace_beat_schedule(trace) -> dict:
    """The Langfuse export entry (#20): present only when the export is enabled, so an off switch leaves
    the schedule exactly as it was."""
    if not trace.enabled:
        return {}
    return {"inference-export-traces": {"task": TRACE_EXPORT_TASK, "schedule": TRACE_EXPORT_EVERY_S}}


celery.conf.beat_schedule.update(trace_beat_schedule(get_settings().trace))

_consumer: RedisStreamConsumer | None = None
_running: dict[str, tuple[ExitStack, object, float]] = {}  # task id -> (open scopes, span handle, start)


@setup_logging.connect
def install_json_logging(**_) -> None:
    """Celery's own log setup is replaced: its records go through the JSON formatter (no third-party text)."""
    try:
        configure_logging("worker", level=get_settings().log_level)
    except Exception:
        pass


@worker_init.connect
def start_worker_telemetry(**_) -> None:
    try:
        configure_telemetry("worker")
    except Exception:
        pass


@worker_process_init.connect
def start_pool_process_telemetry(**_) -> None:
    try:
        configure_telemetry("worker")
    except Exception:
        pass


def _bounded_task_name(task: object) -> str:
    name = getattr(task, "name", None)
    if isinstance(name, str) and name in celery.tasks and not name.startswith("celery."):
        return name
    return "unregistered"


def _carrier_of(task: object) -> dict:
    request = getattr(task, "request", None)
    carrier: dict = {}
    headers = getattr(request, "headers", None)
    if isinstance(headers, dict):
        carrier.update(headers)
    for key in ("afi_request_id", "traceparent"):
        value = getattr(request, key, None)
        if value is not None:
            carrier[key] = value
    return carrier


@before_task_publish.connect
def carry_context_on_publish(headers=None, **_) -> None:
    try:
        if isinstance(headers, dict):
            headers.update(capture())
    except Exception:
        pass


@task_prerun.connect
def open_task_span(task_id=None, task=None, **_) -> None:
    try:
        bounded = _bounded_task_name(task)
        stack = ExitStack()
        try:
            stack.enter_context(restored(_carrier_of(task)))
            handle = stack.enter_context(operation_span(
                f"task {bounded}", kind=SpanKind.CONSUMER,
                attributes={"afi.task": bounded, "afi.request_id": current_request_id() or ""},
            ))
        except BaseException:
            stack.close()
            raise
        _running[str(task_id)] = (stack, handle, time.perf_counter())
    except Exception:
        pass


@task_postrun.connect
def close_task_span(task_id=None, task=None, state=None, **_) -> None:
    try:
        entry = _running.pop(str(task_id), None)
        if entry is None:
            return
        stack, handle, started = entry
        failed = state != "SUCCESS"
        if failed:
            handle.set_outcome("error")
        stack.close()
        record_measure("task", (time.perf_counter() - started) * 1000,
                       {"afi.task": _bounded_task_name(task), "afi.outcome": "error" if failed else "ok"})
    except Exception:
        pass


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


@celery.task(name="proc_drafts.weekly_brief")
def weekly_brief() -> dict:
    """Prepare the Monday brief as a pending « projet à valider » draft (proc_drafts.weekly_brief). The same
    week and the same figures give the same draft, so a redelivered or repeated run creates nothing new. Nothing
    is sent or notified: a person reads, edits and validates it (BF18). Unavailable tender data is a status, not
    a failure; only the exception class is logged."""
    from modules.proc_drafts.contract import DraftRejected, weekly_brief as prepare
    try:
        draft = prepare()
    except DraftRejected as e:
        log.warning("weekly brief not prepared: %s", type(e).__name__)
        return {"status": "unavailable"}
    return {"status": "created", "draft_id": draft.id, "target": draft.target}


@celery.task(name=TRACE_EXPORT_TASK, soft_time_limit=50, time_limit=60)
def export_traces() -> dict:
    """Send the next batch of model-call rows to Langfuse (inference.export_traces, #20): metadata always, text
    only when the capture gate allowed it. A Langfuse or database failure is logged by class name and returned
    as a status: it never propagates, never retries, and never touches a model call (the API does not wait on it)."""
    from modules.inference.contract import export_traces as export
    try:
        return export().model_dump(mode="json")
    except Exception as e:  # class name only: a message can carry a URL
        log.warning("trace export failed: %s", type(e).__name__)
        return {"status": "failed"}


@celery.task(name="proc_drafts.dalila_weekly_brief")
def dalila_weekly_brief() -> dict:
    """Prepare the Dalila Monday brief as a pending « projet à valider » draft (proc_drafts.dalila_weekly_brief) from
    the released cells of the previous Monday..Sunday. The same week and the same figures give the same draft, so a
    redelivered or repeated run creates nothing new; a week with no publishable cell still gives a brief that says
    so. Nothing is sent or notified: a person reads and validates it (BF18). Unavailable data is a status, not a
    failure; only the exception class is logged."""
    from modules.proc_drafts.contract import DraftRejected, dalila_weekly_brief as prepare
    try:
        draft = prepare()
    except DraftRejected as e:
        log.warning("dalila weekly brief not prepared: %s", type(e).__name__)
        return {"status": "unavailable"}
    return {"status": "created", "draft_id": draft.id, "target": draft.target}


@celery.task(name="insights.nightly_summaries")
def nightly_summaries() -> dict:
    """Rebuild the daily summaries of the last complete days (Tunis wall clock, never AS_OF), idempotently."""
    from modules.insights.contract import rebuild_recent_summaries
    return rebuild_recent_summaries().model_dump(mode="json")


@celery.task(name="inference.purge_recordings")
def purge_recordings() -> dict:
    """Delete recorded calls older than the retention window (#21). It runs whatever `recording_enabled`
    says: turning recording off must never leave old recordings behind. Returns the count only."""
    from modules.inference.contract import purge_recordings as purge
    return {"deleted": purge()}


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


@celery.task(name="dalila_learning.night_run")
def night_run() -> dict:
    """The nightly learning run (app.dalila_learning_night.run): stage, evaluate, promote learned synonyms, on the
    Africa/Tunis clock. Safe to run twice; it defers, publishing nothing, when the evaluation cannot run. The report
    carries counts only. No autoretry: the next night, or a manual run, retries."""
    from app.dalila_learning_night import run
    return run().model_dump(mode="json")
