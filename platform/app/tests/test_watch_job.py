"""The daily watch job: schedule, time limits, no network while disabled or with a fake fetcher, and a clean
start on blank settings."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.worker import celery, daily_watch
from modules.inference.tests.netaudit import NetworkAudit
from modules.proc_watch import service
from modules.proc_watch.settings import get_watch_settings

LISTING = "https://portail.invalid/avis"
PAGE = Path(__file__).resolve().parents[2] / "modules/proc_watch/tests/fixtures/fictif_portail_page1.html"
PLATFORM_DIR = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _fresh_watch(monkeypatch):
    monkeypatch.setenv("WATCH_STORE", "memory")
    get_watch_settings.cache_clear()
    service._reset_memory_store()
    yield
    get_watch_settings.cache_clear()
    service._reset_memory_store()


class FakeFetcher:
    def __init__(self):
        self.urls: list[str] = []

    def get(self, url: str) -> bytes:
        self.urls.append(url)
        return PAGE.read_bytes() if url.endswith("=1") else b"<html><body><table id='avis'></table></body></html>"


def test_beat_runs_the_watch_daily():
    entry = celery.conf.beat_schedule["rassed-daily-watch"]
    assert entry["task"] == "proc_watch.daily_run"
    assert entry["task"] in celery.tasks
    schedule = entry["schedule"]
    assert schedule.hour == {6} and schedule.minute == {30}


def test_task_carries_time_limits():
    settings = get_watch_settings()
    task = celery.tasks["proc_watch.daily_run"]
    assert task.soft_time_limit == settings.run_seconds + settings.fetch_seconds + 30
    assert task.time_limit == settings.run_seconds + settings.fetch_seconds + 60
    assert task.soft_time_limit < task.time_limit


def test_default_job_is_disabled_and_opens_no_socket(monkeypatch):
    monkeypatch.setenv("WATCH_ENABLED", "false")
    monkeypatch.setenv("WATCH_LISTING_URL", "")
    get_watch_settings.cache_clear()

    def refuse(settings):
        raise AssertionError("a disabled watch must not build a fetcher")
    monkeypatch.setattr(service, "_build_fetcher", refuse)
    with NetworkAudit() as audit:
        report = daily_watch.run()
    assert report["status"] == "disabled" and report["run_id"] is None
    assert report["pages_read"] == 0 and report["items_new"] == 0
    assert audit.events == []


def test_enabled_job_with_fake_fetcher_opens_no_socket(monkeypatch):
    monkeypatch.setenv("WATCH_ENABLED", "true")
    monkeypatch.setenv("WATCH_LISTING_URL", LISTING)
    get_watch_settings.cache_clear()
    fake = FakeFetcher()
    monkeypatch.setattr(service, "_build_fetcher", lambda settings: fake)
    with NetworkAudit() as audit:
        report = daily_watch.run()
    assert audit.events == []
    assert fake.urls[0] == f"{LISTING}?page=1"
    assert report["status"] in {"ok", "partial"} and report["items_new"] >= 1
    assert report["pages_read"] >= 1


def test_worker_and_app_start_with_blank_watch_settings():
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCH_")}
    env.update({"WATCH_ENABLED": "false", "WATCH_LISTING_URL": "", "WATCH_PAGE_PARAM": "", "WATCH_MAX_PAGES": "",
                "WATCH_RUN_SECONDS": "", "WATCH_FETCH_SECONDS": "", "WATCH_READ_SECONDS": "",
                "WATCH_PAGE_BYTES": "", "WATCH_STALE_HOURS": "", "WATCH_STORE": "memory",
                "EVENTS_TRANSPORT": "memory", "AUDIT_STORE": "memory"})
    code = (
        "import json, app.worker, app.api\n"
        "from fastapi.testclient import TestClient\n"
        "r = TestClient(app.api.app).get('/health/proc_watch')\n"
        "print(json.dumps({'status': r.status_code, 'body': r.json()}))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=PLATFORM_DIR, env=env, capture_output=True,
                          text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["status"] == 200
    assert result["body"]["module"] == "proc_watch"
    assert result["body"]["details"]["enabled"] is False
