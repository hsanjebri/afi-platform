"""The repair pass closes audit gaps after a failed write, without duplicates (in-memory store)."""
import json
import logging
from datetime import timedelta

import pytest

from modules.audit import contract as audit
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import LifecycleEvent, repair_audit_trail
from modules.proc_contracts.service import acknowledge_alert, record_event, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot


def day(k: int):
    return AS_OF + timedelta(days=k)


def j120_in(days: int, n: int = 1, status: str = "under_evaluation", **steps):
    return lot(n, status, opening=days - 121, sent_for_evaluation=days - 110, **steps)


def at_commission(**extra):
    return lot(5, "at_commission", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80,
               evaluation_report=-40, commission_submission=-30, **extra)


def entries():
    return sorted(audit.list_events(module="proc_contracts", limit=1000), key=lambda e: int(e.id))


def keys():
    return [e.dedupe_key for e in entries()]


def fail_calls(monkeypatch, which=(1,), exc=RuntimeError("boom")):
    """audit.record raises on the numbered calls (1-based); the others reach the real store."""
    real, calls = audit.record, []

    def flaky(event):
        calls.append(event.dedupe_key)
        if len(calls) in which:
            raise exc
        return real(event)
    monkeypatch.setattr(audit, "record", flaky)
    return calls


def step(repo, name="commission_file_complete", on=-17):
    return record_event(LifecycleEvent(lot_id="5", step=name, on=day(on), recorded_by="Secrétariat",
                                       confirmed=True), AS_OF, repo)


def test_failed_acknowledge_audit_is_closed_by_next_sync_without_duplicate(monkeypatch, caplog):
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    fail_calls(monkeypatch)
    with caplog.at_level(logging.WARNING):
        with pytest.raises(audit.AuditWriteFailed):
            acknowledge_alert(1, "Responsable", "vu", repo)
    assert repo.alerts[1].status == "acknowledged"
    assert "proc_contracts.alert_history:2" not in keys()
    assert "proc_contracts.alert_acknowledged" in caplog.text and "alert:1" in caplog.text
    assert "proc_contracts.alert_history:2" in caplog.text
    sync_alerts(day(0), repo)
    (ack,) = [e for e in entries() if e.dedupe_key == "proc_contracts.alert_history:2"]
    assert ack.details["repaired"] is True and ack.actor == "Responsable"
    count = len(entries())
    sync_alerts(day(1), repo)                        # a further sync: its own rows only
    assert keys().count("proc_contracts.alert_history:2") == 1
    assert len(entries()) == count + len(repo.history) - 2
    monkeypatch.setattr(service, "repository", lambda: repo)
    assert repair_audit_trail().written == 0         # through the contract


def test_old_row_closed_after_complete_file_is_marked_repaired(monkeypatch):
    repo = InMemoryRepository([at_commission()])
    fail_calls(monkeypatch, which=(1,))
    with pytest.raises(audit.AuditWriteFailed):
        sync_alerts(day(0), repo)                    # the first raised row has no entry
    monkeypatch.undo()
    assert entries() == []
    returned: set[int] = set()
    real_save = repo.save_alerts_with_history

    def spy(changes):
        out = real_save(changes)
        returned.update(r.id for _, rows in out for r in rows)
        return out
    repo.save_alerts_with_history = spy
    step(repo, on=-35)                               # before the submission: same level, the flag clears
    # event-only pass: the step entry, nothing for alerts
    assert [e.action for e in entries()] == ["proc_contracts.step_recorded"]
    history_before = len(repo.history)
    sync_alerts(day(0), repo)                        # flag clears; alert saved, no new history row
    assert len(repo.history) == history_before and returned == set()
    art72 = [e for e in entries() if e.details.get("milestone") == "control_commission_opinion"]
    assert len(art72) == 1 and art72[0].details["repaired"] is True
    assert "complete_file_not_validated" not in art72[0].details["flags"]
    assert all(e.details["repaired"] is True for e in entries() if "history_id" in e.details)
    assert all(e.details["history_id"] not in returned or not e.details["repaired"]
               for e in entries() if "history_id" in e.details)


def test_audit_failure_log_carries_no_exception_text(monkeypatch, caplog):
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    fail_calls(monkeypatch, exc=RuntimeError("MARKER-91c2 by=Responsable"))
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(audit.AuditWriteFailed) as info:
            acknowledge_alert(1, "Responsable", None, repo)
    assert "MARKER-91c2" not in caplog.text and "MARKER-91c2" not in str(info.value)
    assert all(r.exc_info is None for r in caplog.records)
    assert info.value.__cause__ is None and info.value.__suppress_context__ is True
    assert info.value.error_type == "RuntimeError"


def test_sync_failing_midway_is_completed_by_rerun_without_duplicate(monkeypatch):
    repo = InMemoryRepository([j120_in(3, 1), j120_in(5, 2)])
    fail_calls(monkeypatch, which=(2,))
    with pytest.raises(audit.AuditWriteFailed):
        sync_alerts(day(0), repo)
    assert len(entries()) == 1 and len(repo.history) == 2
    monkeypatch.undo()
    sync_alerts(day(0), repo)
    assert sorted(keys()) == ["proc_contracts.alert_history:1", "proc_contracts.alert_history:2"]
    sync_alerts(day(0), repo)
    assert len(entries()) == 2


def test_failed_step_audit_is_closed_by_next_sync(monkeypatch):
    other = lot(6, "at_commission", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80,
                evaluation_report=-40, commission_submission=-30)
    repo = InMemoryRepository([at_commission(), other])
    step(repo)                                       # lot 5: written at once (event 1)
    fail_calls(monkeypatch)
    with pytest.raises(audit.AuditWriteFailed):
        record_event(LifecycleEvent(lot_id="6", step="commission_file_complete", on=day(-17),
                                    recorded_by="Secrétariat", confirmed=True), AS_OF, repo)   # event 2
    assert len(repo.events) == 2 and len(entries()) == 1
    monkeypatch.undo()
    sync_alerts(day(0), repo)
    immediate, closed = [e for e in entries() if e.action == "proc_contracts.step_recorded"]
    assert (immediate.dedupe_key, closed.dedupe_key) == ("proc_contracts.step_recorded:1",
                                                         "proc_contracts.step_recorded:2")
    assert closed.validation.at == closed.at and immediate.validation.at == immediate.at

    def shape(e):
        d = e.model_dump(mode="json", exclude={"id", "recorded_at", "at", "dedupe_key"})
        d["validation"].pop("at")
        d["details"].pop("event_id")
        return json.loads(json.dumps(d).replace("lot:6", "lot:5"))
    assert shape(closed) == shape(immediate)


def test_repair_backfills_history_written_before_audit_existed(monkeypatch):
    repo = InMemoryRepository([at_commission()])
    monkeypatch.setattr(audit, "record", lambda event: event)       # audit absent: nothing is stored
    sync_alerts(day(0), repo)
    acknowledge_alert(1, "X", "n", repo)
    step(repo)
    monkeypatch.undo()
    assert entries() == []
    expected = len(repo.history) + len(repo.events)
    report = service.repair_audit_trail(repo)
    assert (report.checked, report.written) == (expected, expected)
    assert all(e.details["repaired"] is True for e in entries() if "history_id" in e.details)
    assert service.repair_audit_trail(repo).written == 0


def test_audit_rejected_passes_through_the_writer(monkeypatch):
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)

    def rejected(event):
        raise audit.AuditRejected("x")

    monkeypatch.setattr(audit, "record", rejected)
    with pytest.raises(audit.AuditRejected) as info:
        acknowledge_alert(1, "X", "n", repo)
    assert not isinstance(info.value, audit.AuditWriteFailed)
