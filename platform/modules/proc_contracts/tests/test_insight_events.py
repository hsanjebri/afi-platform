"""Events published for the insights engine: acknowledgement, resolution, session reference (in-memory store)."""
import logging
from datetime import UTC, datetime, timedelta

import pytest

from kernel.events import bus
from modules.identity import contract as identity
from modules.identity.contract import SessionRef, SessionRefKeyMissing
from modules.proc_contracts.adapters import http
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import AlertRejected, LifecycleEvent
from modules.proc_contracts.service import acknowledge_alert, list_stored_alerts, record_event, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot

NAMES = ("proc_contracts.step_recorded", "proc_contracts.alert_raised", "proc_contracts.alert_acknowledged",
         "proc_contracts.alert_resolved")
SESSION_KEYS = {"session_ref", "session_key_fp", "actor_kind"}
REF = SessionRef(ref="a" * 64, key_fp="b" * 8)


def day(k: int):
    return AS_OF + timedelta(days=k)


def j120_in(days: int, n: int = 1):
    return lot(n, "under_evaluation", opening=days - 121, sent_for_evaluation=days - 110)


@pytest.fixture
def seen():
    got: list = []
    for name in NAMES:
        bus.subscribe(name, got.append)
    yield got
    for name in NAMES:
        bus.unsubscribe(name, got.append)


def named(seen, name):
    return [e for e in seen if e.name == name]


def test_acknowledge_publishes_one_event_without_note_or_author(seen):
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    (alert,) = list_stored_alerts(repo=repo)
    seen.clear()
    acknowledge_alert(alert.id, "Prénom Nom", "NOTE-MARKER", repo, session=REF)
    (event,) = seen
    assert event.name == "proc_contracts.alert_acknowledged" and event.source == "proc_contracts"
    assert set(event.payload) == {"alert_id", "lot_id", "milestone", "level"} | SESSION_KEYS
    assert event.payload["alert_id"] == alert.id and event.payload["lot_id"] == alert.lot_id
    assert event.payload["session_ref"] == "a" * 64 and event.payload["session_key_fp"] == "b" * 8
    assert event.payload["actor_kind"] == "user"
    flat = str(event.payload)
    assert "NOTE-MARKER" not in flat and "Prénom Nom" not in flat


def test_refused_acknowledge_publishes_nothing(seen):
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    (alert,) = list_stored_alerts(repo=repo)
    acknowledge_alert(alert.id, "x", None, repo)
    seen.clear()
    with pytest.raises(AlertRejected):
        acknowledge_alert(alert.id, "x", None, repo)        # already acknowledged
    with pytest.raises(AlertRejected):
        acknowledge_alert(alert.id, "  ", None, repo)       # no author
    assert seen == []


def test_resolution_publishes_alert_resolved_once(seen):
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    repo.lots = {"1": lot(1, "signed", opening=-118, sent_for_evaluation=-107)}
    seen.clear()
    report = sync_alerts(day(1), repo)
    resolved = named(seen, "proc_contracts.alert_resolved")
    assert report.resolved == 1 and len(resolved) == 1
    p = resolved[0].payload
    assert set(p) == {"alert_id", "lot_id", "milestone", "level"} | SESSION_KEYS
    assert (p["session_ref"], p["session_key_fp"], p["actor_kind"]) == (None, None, "system")
    seen.clear()
    sync_alerts(day(2), repo)
    assert named(seen, "proc_contracts.alert_resolved") == []


def test_published_count_still_counts_raised_only(seen):
    repo = InMemoryRepository([j120_in(3)])
    first = sync_alerts(day(0), repo)
    repo.lots = {"1": lot(1, "signed", opening=-118, sent_for_evaluation=-107)}
    second = sync_alerts(day(1), repo)
    assert first.published == 1 and second.published == 0 and second.resolved == 1
    assert len(named(seen, "proc_contracts.alert_raised")) == 1
    assert len(named(seen, "proc_contracts.alert_resolved")) == 1


def test_alert_raised_carries_system_actor(seen):
    sync_alerts(day(0), InMemoryRepository([j120_in(3)]))
    (event,) = named(seen, "proc_contracts.alert_raised")
    assert event.payload["session_ref"] is None and event.payload["session_key_fp"] is None
    assert event.payload["actor_kind"] == "system" and event.payload["change"] == "raised"


@pytest.mark.parametrize("session, expected", [(REF, ("a" * 64, "b" * 8)), (None, (None, None))])
def test_step_recorded_carries_session_ref_and_actor_kind(seen, session, expected):
    repo = InMemoryRepository([lot(1, "published", tuneps_insertion=-20)])
    saved = record_event(LifecycleEvent(lot_id="1", step="opening", on=day(-5), confirmed=True,
                                        recorded_by="u1"), AS_OF, repo, session=session)
    (event,) = named(seen, "proc_contracts.step_recorded")
    assert (event.payload["session_ref"], event.payload["session_key_fp"]) == expected
    assert event.payload["actor_kind"] == "user" and event.payload["lot_id"] == saved.lot_id
    assert "token_hash" not in event.payload


def test_missing_key_publishes_without_reference(monkeypatch, caplog):
    def refuse(request):
        raise SessionRefKeyMissing("no key")
    monkeypatch.setattr(identity, "session_ref", refuse)
    with caplog.at_level(logging.ERROR):
        assert http._session(object()) is None
    assert len(caplog.records) == 1 and "SESSION_REF_KEY" in caplog.records[0].getMessage()

    def boom(request):
        raise RuntimeError("other")
    monkeypatch.setattr(identity, "session_ref", boom)
    with pytest.raises(RuntimeError, match="other"):
        http._session(object())
