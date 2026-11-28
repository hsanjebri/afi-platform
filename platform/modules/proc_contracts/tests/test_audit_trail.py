"""Audit entries written by proc_contracts right after each commit (in-memory store, synthetic lots only)."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from modules.audit import contract as audit
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import AlertRejected, EventRejected, LifecycleEvent
from modules.proc_contracts.service import acknowledge_alert, record_event, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot

NOTE = "texte libre tapé par une personne"
LISTED = {"history_id", "alert_key", "milestone", "kind", "rule_status", "flags", "system_note", "has_note",
          "repaired"}


def day(k: int):
    return AS_OF + timedelta(days=k)


def j120_in(days: int, n: int = 1, status: str = "under_evaluation", **steps):
    return lot(n, status, opening=days - 121, sent_for_evaluation=days - 110, **steps)


def at_commission(**extra):
    return lot(5, "at_commission", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80,
               evaluation_report=-40, commission_submission=-30, **extra)


def entries(target: str | None = None, module: str | None = "proc_contracts"):
    """Stored entries, oldest first."""
    return sorted(audit.list_events(target, module=module, limit=1000), key=lambda e: int(e.id))


def step(repo, lot_id="5", name="commission_file_complete", on=-17, **kw):
    return record_event(LifecycleEvent(lot_id=lot_id, step=name, on=day(on), recorded_by="Secrétariat",
                                       confirmed=True, **kw), AS_OF, repo)


def test_acknowledge_writes_one_entry_without_the_note():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    acknowledge_alert(1, " Responsable achats ", NOTE, repo, now=datetime(2026, 11, 27, 10, 15, tzinfo=UTC))
    (raised, ack) = entries("alert:1")
    assert (ack.action, ack.actor, ack.actor_kind, ack.target) == (
        "proc_contracts.alert_acknowledged", "Responsable achats", "user", "alert:1")
    assert ack.details["has_note"] is True and "system_note" not in ack.details
    assert ack.details["repaired"] is False and ack.calculation is None
    assert NOTE not in ack.model_dump_json()
    assert ack.dedupe_key == "proc_contracts.alert_history:2"


def test_refused_acknowledge_writes_nothing():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    before = len(entries())
    with pytest.raises(AlertRejected):
        acknowledge_alert(1, "   ", None, repo)
    with pytest.raises(Exception):
        acknowledge_alert(999, "X", None, repo)
    acknowledge_alert(1, "X", None, repo)
    after_ok = len(entries())
    assert after_ok == before + 1
    with pytest.raises(AlertRejected):
        acknowledge_alert(1, "Y", None, repo)           # already acknowledged
    repo.lots.clear()
    sync_alerts(day(0), repo)                           # resolves the alert
    after_resolve = len(entries())
    with pytest.raises(AlertRejected):
        acknowledge_alert(1, "Y", None, repo)           # resolved
    assert len(entries()) == after_resolve


def test_sync_writes_one_entry_per_history_row():
    repo = InMemoryRepository([at_commission()])        # J120 and the art. 72 alert are both active
    sync_alerts(day(0), repo)
    got = entries()
    assert len(repo.history) == 2 and len(got) == 2
    assert {e.action for e in got} == {"proc_contracts.alert_raised"}
    for e in got:
        assert e.actor == "system" and e.actor_kind == "system"
        assert e.details["system_note"].startswith("Alerte levée au niveau")
        assert e.details["repaired"] is False and "has_note" not in e.details
        assert {"kind", "rule_status", "flags"} <= set(e.details)
        assert e.calculation.name == "proc_contracts.sync_alerts"
        assert e.calculation.inputs["as_of"] == day(0).isoformat()
        assert e.at == datetime(2026, 11, 27, tzinfo=UTC)
        assert {"alert:" + e.target.split(":")[1], f"lot:5"} <= {s.ref for s in e.sources if s.kind == "record"}


def test_level_change_entry_carries_the_level_note():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    sync_alerts(day(3), repo)
    (raised, changed) = entries("alert:1")
    assert changed.action == "proc_contracts.alert_level_changed"
    assert changed.details["system_note"] == "Niveau rappel → échéance."
    assert changed.calculation.output == {"action": "level_changed"}


def test_seen_again_entry():
    t = j120_in(3)
    repo = InMemoryRepository([t])
    sync_alerts(day(0), repo)
    del repo.lots[t.id]
    sync_alerts(day(0), repo)
    repo.lots[t.id] = t
    sync_alerts(day(1), repo)
    got = entries("alert:1")
    assert [e.action for e in got] == ["proc_contracts.alert_raised", "proc_contracts.alert_resolved",
                                       "proc_contracts.alert_seen_again"]
    assert [e.details["history_id"] for e in got] == [1, 2, 3]


def _resolve_after_sync(repo):
    sync_alerts(day(0), repo)
    repo.lots.clear()
    sync_alerts(day(0), repo)
    return entries("alert:1")[-1]


def test_resolution_entry_and_article_source(tmp_path, monkeypatch):
    """A reference backed by a real confirmation is cited by the resolved entry."""
    from kernel.config import get_settings
    from modules.proc_contracts.tests.test_stored_alerts_citation import J120, Catalogue, corpus
    from modules.proc_rules import contract as rules
    text_id, version = corpus()
    cat = Catalogue(tmp_path, monkeypatch, text_id)
    try:
        rules.confirm_rule(J120, text_id, version, "Personne Inventee", attested=True)
        repo = InMemoryRepository([j120_in(3)])
        resolved = _resolve_after_sync(repo)
        assert repo.alerts[1].legal_reference is not None            # stored with the confirmed reference
        assert resolved.action == "proc_contracts.alert_resolved"
        assert resolved.details["system_note"] == "Lot absent des données : alerte close."
        article = [s for s in resolved.sources if s.kind == "article"]
        assert [(s.ref, s.version) for s in article] == [("51", version)]
        assert any(s.kind == "rule" and s.ref == repo.alerts[1].rule_id for s in resolved.sources)
    finally:
        monkeypatch.delenv("RASSED_RULES_FILE", raising=False)
        get_settings.cache_clear()
        del cat


def test_reference_planted_without_confirmation_is_not_cited():
    from modules.proc_contracts.contract import LegalReference
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    ref = LegalReference(rule_id="offer_validity_legal_120", due=day(2), kind="legal", rule_status="active",
                         source="decree", article="50", version="2024")
    repo.alerts[1] = repo.alerts[1].model_copy(update={"legal_reference": ref})
    repo.lots.clear()
    sync_alerts(day(0), repo)
    resolved = entries("alert:1")[-1]
    assert resolved.action == "proc_contracts.alert_resolved"
    assert [s for s in resolved.sources if s.kind == "article"] == []


def test_control_commission_alert_keeps_classification_and_caveat():
    repo = InMemoryRepository([at_commission()])
    sync_alerts(day(0), repo)
    (art72,) = [e for e in entries() if e.details["milestone"] == "control_commission_opinion"]
    assert art72.details["kind"] == "legal" and art72.details["rule_status"] == "to_confirm"
    assert "complete_file_not_validated" in art72.details["flags"]


def test_resync_same_day_writes_nothing_new():
    repo = InMemoryRepository([j120_in(3), at_commission()])
    sync_alerts(day(0), repo)
    first = entries()
    sync_alerts(day(0), repo)
    assert entries() == first


def test_backwards_sync_writes_nothing():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(1), repo)
    before = entries()
    with pytest.raises(ValueError):
        sync_alerts(day(0), repo)
    assert entries() == before


def test_record_event_entry_carries_confirmed_validation():
    repo = InMemoryRepository([at_commission()])
    rec = step(repo, note=NOTE)
    (e,) = entries()
    assert (e.action, e.target, e.actor, e.actor_kind) == (
        "proc_contracts.step_recorded", "lot:5", "Secrétariat", "user")
    assert e.validation.by == "Secrétariat" and e.validation.decision == "confirmed"
    assert e.validation.at == rec.recorded_at.astimezone(UTC) and e.at == e.validation.at
    assert e.calculation.name == "proc_contracts.derive_status"
    assert e.calculation.inputs == {"step": "commission_file_complete", "on": day(-17).isoformat(), "previous": None}
    assert e.calculation.output == {"status_before": rec.status_before, "status_after": rec.status_after}
    assert e.details["has_note"] is True and NOTE not in e.model_dump_json()
    assert e.dedupe_key == "proc_contracts.step_recorded:1"


def test_refused_step_writes_nothing():
    repo = InMemoryRepository([at_commission()])
    with pytest.raises(EventRejected):
        record_event(LifecycleEvent(lot_id="5", step="commission_file_complete", on=day(-17), recorded_by="X"),
                     AS_OF, repo)                       # not confirmed
    with pytest.raises(EventRejected):
        record_event(LifecycleEvent(lot_id="5", step="commission_file_complete", on=day(-17), recorded_by=" ",
                                    confirmed=True), AS_OF, repo)
    with pytest.raises(EventRejected):
        step(repo, lot_id="404")
    with pytest.raises(EventRejected):
        step(repo, on=1)                                # future date
    assert entries() == []


def test_entries_do_not_leak_between_tests_first():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    (e,) = entries()
    assert e.dedupe_key == "proc_contracts.alert_history:1" and e.details["repaired"] is False


def test_entries_do_not_leak_between_tests_second():
    repo = InMemoryRepository([j120_in(3, n=2)])
    sync_alerts(day(0), repo)
    (e,) = entries()
    assert e.dedupe_key == "proc_contracts.alert_history:1" and e.details["alert_key"] == "2:j120"
    assert e.details["repaired"] is False


def test_every_entry_passes_check_event_and_has_only_the_listed_keys():
    repo = InMemoryRepository([j120_in(3), at_commission()])
    sync_alerts(day(0), repo)
    acknowledge_alert(1, "X", NOTE, repo)
    step(repo, note=NOTE)
    sync_alerts(day(3), repo)
    got = entries()
    assert len(got) >= 6
    for e in got:
        audit.check_event(e)
        json.dumps(e.model_dump(mode="json"))
        if e.action == "proc_contracts.step_recorded":
            assert set(e.details) == {"event_id", "step", "on", "previous", "correction", "flags", "has_note"}
        else:
            assert set(e.details) <= LISTED
            assert {"history_id", "alert_key", "milestone", "kind", "rule_status", "flags", "repaired"} <= set(e.details)
            assert ("system_note" in e.details) != ("has_note" in e.details)


def test_whitespace_only_note_gives_has_note_false():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    acknowledge_alert(1, "X", "   ", repo)
    ack = entries("alert:1")[-1]
    assert ack.action == "proc_contracts.alert_acknowledged"
    assert ack.details["has_note"] is False


def test_first_sync_backfills_existing_history_through_sync_alerts(monkeypatch):
    repo = InMemoryRepository([at_commission()])
    monkeypatch.setattr(audit, "record", lambda event: event)       # audit absent: nothing is stored
    sync_alerts(day(0), repo)
    acknowledge_alert(1, "X", "n", repo)
    step(repo)
    sync_alerts(day(0), repo)                                       # the step's level change, still unaudited
    monkeypatch.undo()
    assert entries() == []
    sync_alerts(day(0), repo)
    stored = entries()
    assert len(stored) == len(repo.history) + len(repo.events)
    assert len({e.dedupe_key for e in stored}) == len(stored)
    alert_entries = [e for e in stored if "history_id" in e.details]
    assert len(alert_entries) == len(repo.history)
    assert all(e.details["repaired"] is True for e in alert_entries)
