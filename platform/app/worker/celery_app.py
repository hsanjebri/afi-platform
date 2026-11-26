"""Celery worker entry point: `celery -A app.worker.celery_app worker`."""
from celery import Celery

from kernel.config import get_settings

celery = Celery("rassed", broker=get_settings().redis_url, backend=get_settings().redis_url)
