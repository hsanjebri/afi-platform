"""The watch's health line: ok when off, degraded when it cannot be trusted, down when its store fails."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from modules.proc_watch import service
from modules.proc_watch.adapters.memory import MemoryWatchStore
from modules.proc_watch.contract import RunReport
from modules.proc_watch.settings import get_watch_settings

T = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
LISTING = "https://portail.invalid/avis"
ALLOWED = {"enabled", "last_run_at", "last_status", "pages_read", "items_new", "items_failed", "failures",
           "pending_items"}


@pytest.fixture
def configure(monkeypatch):
    def apply(**env):
        values = {"WATCH_ENABLED": "true", "WATCH_LISTING_URL": LISTING, "WATCH_STORE": "memory"}
        values.update(env)
        for key, value in values.items():
            monkeypatch.setenv(key, value)
        get_watch_settings.cache_clear()
    apply()
    yield apply
    get_watch_settings.cache_clear()


@pytest.fixture
def s():
    return MemoryWatchStore()


def finished_run(s, status="ok", at=T, **counts):
    run_id = s.start_run(at)
    s.finish_run(run_id, RunReport(run_id=run_id, status=status, started_at=at, finished_at=at, **counts))
    return run_id


class BrokenStore:
    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise ConnectionError("https://portail.invalid secret")
        return fail


def test_disabled_health_is_ok(configure):
    configure(WATCH_ENABLED="false", WATCH_LISTING_URL="")
    result = service.health(store=BrokenStore())      # a disabled watch does not even look at the store
    assert (result.status, result.module, result.db_schema) == ("ok", "proc_watch", "proc_watch")
    assert result.details == {"enabled": False}


def test_never_run_is_degraded(s, configure):
    result = service.health(store=s, now=T)
    assert result.status == "degraded"
    assert result.details["enabled"] is True and result.details["last_status"] is None


def test_stale_run_is_degraded(s, configure):
    configure(WATCH_STALE_HOURS="36")
    finished_run(s)
    assert service.health(store=s, now=T + timedelta(hours=36)).status == "ok"
    assert service.health(store=s, now=T + timedelta(hours=36, seconds=1)).status == "degraded"


def test_failed_last_run_is_degraded(s, configure):
    finished_run(s, "ok")
    finished_run(s, "failed", failures={"FetchNetwork": 1})
    result = service.health(store=s, now=T)
    assert result.status == "degraded" and result.details["last_status"] == "failed"


def test_partial_last_run_is_ok(s, configure):
    finished_run(s, "partial", pages_read=1, failures={"FetchNetwork": 1})
    assert service.health(store=s, now=T).status == "ok"


def test_interrupted_run_is_degraded(s, configure):
    configure(WATCH_RUN_SECONDS="100", WATCH_FETCH_SECONDS="20")
    s.start_run(T)                                           # still `running`
    limit = timedelta(seconds=2 * (100 + 20))
    assert service.health(store=s, now=T + limit).status == "ok"
    assert service.health(store=s, now=T + limit + timedelta(seconds=1)).status == "degraded"


def test_store_error_is_down_with_class_name(configure):
    result = service.health(store=BrokenStore(), now=T)
    assert result.status == "down" and result.details == {"error": "ConnectionError"}


def test_health_details_carry_no_page_text(s, configure):
    finished_run(s, "partial", pages_read=2, items_new=3, items_failed=1, failures={"StorageBroke": 1})
    result = service.health(store=s, now=T)
    assert set(result.details) == ALLOWED
    assert result.details["failures"] == {"StorageBroke": 1} and result.details["pending_items"] == 0
    text = json.dumps(result.details)
    for forbidden in ("portail.invalid", "http", "zorbles", "Avis fictif"):
        assert forbidden not in text
