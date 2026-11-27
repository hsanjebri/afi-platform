"""Celery worker entry point: `celery -A app.worker worker -B` (run from platform/; -B runs the
daily schedule in the same process, fine for one worker)."""
from collections import Counter

from celery import Celery
from celery.schedules import crontab

from kernel.config import get_settings
from kernel.events import Event, bus

celery = Celery("afi_platform", broker=get_settings().redis_url, backend=get_settings().redis_url)
celery.conf.timezone = "Africa/Tunis"
celery.conf.beat_schedule = {
    "rassed-daily-alerts": {"task": "proc_contracts.daily_alerts", "schedule": crontab(hour=7, minute=0)},
}


@celery.task(name="platform.ping")
def ping() -> str:
    """Liveness check: `celery -A app.worker call platform.ping`."""
    return "pong"


@celery.task(name="proc_contracts.daily_alerts")
def daily_alerts() -> dict:
    """Compute today's alerts and publish each one on the event bus (proc_contracts.alert_raised).
    Nothing is sent outside: notifying people stays a human decision (BF18)."""
    from modules.proc_contracts.contract import list_alerts
    alerts = list_alerts()
    for a in alerts:
        bus.publish(Event("proc_contracts.alert_raised", a.model_dump(mode="json"), "proc_contracts"))
    return {"alerts": len(alerts), "by_level": dict(Counter(a.level for a in alerts))}
