"""Worker wiring of insights: beat job, handlers, consumer start id, and the HTTP session reference."""
import re
from datetime import UTC, datetime
from hashlib import sha256
from types import SimpleNamespace

import pytest

import app.bus as event_bus
import app.worker as worker
from app.api import app as api_app
from kernel.config import get_settings
from kernel.events import Event, bus
from modules.identity import contract as identity
from modules.identity.contract import SESSION_COOKIE
from modules.identity.passwords import hash_token
from modules.identity.settings import get_session_ref_settings
from modules.insights import contract as insights
from modules.insights import projection
from modules.insights.contract import CAPTURED_EVENTS, CapturedEvent, InsightsUnavailable, SummaryRebuild
from modules.identity.testing import signed_in_client
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.tests.helpers import AS_OF, lot

KEY = "k" * 40  # fake test value
NOTE = "SYNTH-NOTE-91ab"


class _NoDbStore:
    def __init__(self) -> None:
        self.events: list[CapturedEvent] = []

    def insert_event(self, captured: CapturedEvent) -> bool:
        if any(e.event_id == captured.event_id for e in self.events):
            return False
        self.events.append(captured)
        return True


@pytest.fixture(autouse=True)
def _no_db_store():
    with insights.capture_store(_NoDbStore()) as store:
        yield store
    worker.stop_event_consumer()
    for name in CAPTURED_EVENTS:
        bus.unsubscribe(name, worker.capture_insight)
    bus.unsubscribe("*", worker.log_received_event)
    bus.use_transport(None)


def test_beat_runs_nightly_summaries():
    entry = worker.celery.conf.beat_schedule["insights-nightly-summaries"]
    assert entry["task"] == "insights.nightly_summaries"
    schedule = entry["schedule"]
    assert schedule.hour == {2} and schedule.minute == {30}


def test_nightly_task_rebuilds_the_recent_window(monkeypatch):
    calls: list[tuple] = []
    result = SummaryRebuild(day_from="2026-11-20", day_to="2026-11-26", events=3, groups=2)

    def fake(*args, **kwargs):
        calls.append((args, kwargs))
        return result

    monkeypatch.setattr(insights, "rebuild_recent_summaries", fake)
    assert worker.nightly_summaries.run() == result.model_dump(mode="json")
    assert calls == [((), {})]


def _record_start(monkeypatch):
    seen: dict = {}

    class FakeConsumer:
        def stop(self) -> bool:
            return True

    def fake_start(group, settings=None, **kwargs):
        seen["group"] = group
        seen["kwargs"] = kwargs
        seen["handlers"] = {n: list(bus._handlers.get(n, [])) for n in CAPTURED_EVENTS}
        return FakeConsumer()

    monkeypatch.setattr(event_bus, "start_consumer", fake_start)
    return seen


def test_insight_handlers_subscribed_before_consumer_and_removed_on_stop(monkeypatch):
    seen = _record_start(monkeypatch)
    worker.start_event_consumer()
    try:
        assert seen["group"] == "worker"
        assert all(worker.capture_insight in hs for hs in seen["handlers"].values())
        assert set(seen["handlers"]) == set(CAPTURED_EVENTS)
    finally:
        worker.stop_event_consumer()
    assert all(worker.capture_insight not in bus._handlers.get(n, []) for n in CAPTURED_EVENTS)


def test_worker_subscribes_dalila_events(monkeypatch):
    from modules.dalila_conversation.contract import INSIGHT_EVENTS

    seen = _record_start(monkeypatch)
    worker.start_event_consumer()
    try:
        for name in INSIGHT_EVENTS:
            assert worker.capture_insight in seen["handlers"][name], name
    finally:
        worker.stop_event_consumer()
    assert all(worker.capture_insight not in bus._handlers.get(n, []) for n in INSIGHT_EVENTS)


def test_dalila_event_is_captured_not_ignored():
    event = Event("dalila_conversation.search_unmet", {
        "governorate_id": 10, "zone_code": 1, "area_band": "unknown", "outcome": "none_found", "candidates": 0,
        "session_ref": None, "session_key_fp": None, "actor_kind": "user"}, "dalila_conversation")
    assert insights.capture(event) == "stored"


def test_worker_group_starts_at_stream_start(monkeypatch):
    real_start = event_bus.start_consumer
    seen = _record_start(monkeypatch)
    worker.start_event_consumer()
    worker.stop_event_consumer()
    assert seen["kwargs"]["start_id"] == "0"

    calls: list[dict] = []

    class FakeRedisConsumer:
        def __init__(self, *args, **kwargs):
            calls.append(kwargs)

        def start(self) -> None:
            pass

    monkeypatch.setattr(event_bus, "RedisStreamConsumer", FakeRedisConsumer)
    settings = SimpleNamespace(events_transport="redis", redis_url="redis://127.0.0.1:1/0",
                               events_stream="s", events_maxlen=10)
    assert real_start("x", settings, start_id="0") is not None
    assert real_start("x", settings) is not None
    assert [c["start_id"] for c in calls] == ["0", "$"]


# ---- HTTP actions carry a session reference only ----------------------------------------------------------

@pytest.fixture
def repo(monkeypatch):
    r = InMemoryRepository([
        lot(5, "at_commission", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80,
            evaluation_report=-40, commission_submission=-30),
        lot(1, "under_evaluation", opening=3 - 121, sent_for_evaluation=-100),
    ])
    monkeypatch.setattr(service, "repository", lambda: r)
    service.sync_alerts(AS_OF, r)
    return r


@pytest.fixture
def published():
    got: list[Event] = []
    bus.subscribe("*", got.append)
    yield got
    bus.unsubscribe("*", got.append)


def _set_key(monkeypatch, value: str) -> None:
    monkeypatch.setenv("SESSION_REF_KEY", value)
    get_session_ref_settings.cache_clear()


def _do_actions(client, repo) -> None:
    alert_id = service.list_stored_alerts(n=1, repo=repo)[0].id
    r1 = client.post("/lots/5/events", json={"step": "commission_file_complete", "on": "2026-11-10",
                                              "confirmed": True, "note": NOTE})
    r2 = client.post(f"/alerts/{alert_id}/acknowledge", json={"note": NOTE})
    assert r1.status_code == 201, r1.text
    assert r2.status_code == 200, r2.text


def test_http_actions_carry_a_session_ref_only(monkeypatch, repo, published):
    _set_key(monkeypatch, KEY)
    try:
        client, user = signed_in_client(api_app, monkeypatch, ["procurement_officer", "committee_secretariat"])
        cookie = client.cookies.get(SESSION_COOKIE)
        request = SimpleNamespace(cookies={SESSION_COOKIE: cookie}, state=SimpleNamespace())
        expected = identity.session_ref(request)
        assert expected is not None
        _do_actions(client, repo)
    finally:
        get_session_ref_settings.cache_clear()
    events = [e for e in published if e.name in {"proc_contracts.step_recorded",
                                                  "proc_contracts.alert_acknowledged"}]
    assert sorted(e.name for e in events) == ["proc_contracts.alert_acknowledged", "proc_contracts.step_recorded"]
    for e in events:
        assert e.payload["session_ref"] == expected.ref
        assert e.payload["session_ref"] not in (cookie, hash_token(cookie))
        assert re.fullmatch(r"[0-9a-f]{8}", e.payload["session_key_fp"])
        assert e.payload["session_key_fp"] == sha256(KEY.encode()).hexdigest()[:8]
        assert e.payload["actor_kind"] == "user"
        captured = projection.project(e)
        assert captured is not None and captured.session_ref == expected.ref
        dump = captured.model_dump_json()
        for forbidden in (NOTE, user.id, cookie, hash_token(cookie)):
            assert forbidden not in dump


def test_http_actions_without_key_still_record(monkeypatch, repo, published):
    _set_key(monkeypatch, "")
    try:
        client, _ = signed_in_client(api_app, monkeypatch, ["procurement_officer", "committee_secretariat"])
        _do_actions(client, repo)
    finally:
        get_session_ref_settings.cache_clear()
    events = [e for e in published if e.name in {"proc_contracts.step_recorded",
                                                  "proc_contracts.alert_acknowledged"}]
    assert len(events) == 2
    assert all(e.payload["session_ref"] is None for e in events)


def test_capture_handler_propagates_unavailable():
    class Broken:
        def insert_event(self, captured: CapturedEvent) -> bool:
            raise InsightsUnavailable("down")

    event = Event("proc_contracts.alert_raised", {"id": 1, "lot_id": "L1"}, "proc_contracts")
    with insights.capture_store(Broken()), pytest.raises(InsightsUnavailable):
        worker.capture_insight(event)
