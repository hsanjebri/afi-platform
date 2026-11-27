"""Celery worker entry point: `celery -A app.worker worker` (run from platform/)."""
from celery import Celery

from kernel.config import get_settings

celery = Celery("afi_platform", broker=get_settings().redis_url, backend=get_settings().redis_url)


@celery.task(name="platform.ping")
def ping() -> str:
    """Liveness check: `celery -A app.worker call platform.ping`."""
    return "pong"
