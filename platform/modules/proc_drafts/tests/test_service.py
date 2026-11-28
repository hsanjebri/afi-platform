"""The trust gate's rules (#50) on the memory store: who changes what, when, and what the audit trail keeps."""
from datetime import UTC, date, datetime, timedelta

import pytest

from modules.audit import contract as audit
from modules.proc_drafts import service
from modules.proc_drafts.adapters.memory import MemoryDraftStore
from modules.proc_drafts.contract import (
    EDITABLE_FIELDS, MAX_TEXT_LENGTH, REQUIRED_FIELDS, Actor, DraftCalculation, DraftNotFound, DraftRejected,
)

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
OFFICER = Actor(id="u-officer", name="Responsable achats")
DG = Actor(id="u-dg", name="Directeur général")


def reminder_fields(**over):
    fields = {"tender_label": "AO 12", "milestone_label": "J120 (fin de validité des offres)", "due": "2026-12-05",
              "days_left": 7, "level_label": "rappel", "rule_kind": "contractuel",
              "source": "Tracking sheet: opening + 1 + 120 days", "recipient": "Service des marchés",
              "subject": "Relance : AO 12", "extra_paragraph": ""}
    fields.update(over)
    return fields


@pytest.fixture
def s():
    return MemoryDraftStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    """The audit entries written, captured at the audit contract (the one door this module uses)."""
    written: list[audit.AuditEvent] = []

    def record(event):
        audit.check_event(event)   # the trail's own rules still apply
        written.append(event)
        return event

    monkeypatch.setattr(audit, "record", record)
    return written


def make(s, target="alert:1", **over):
    return service.create_draft("reminder_letter", target, "Relance AO 12", reminder_fields(**over), now=NOW,
                                calculation=DraftCalculation(name="offer_validity_j120", version="active",
                                                             inputs={"alert_id": 1}, output={"days_left": 7}),
                                store=s)


def test_created_draft_is_pending_and_labelled(s):
    d = make(s)
    assert (d.status, d.label, d.version, d.created_by) == ("pending", "projet à valider", 1, "system")
    got = service.get_draft(d.id, store=s)
    assert [(e.action, e.actor) for e in got.history] == [("created", None)]


def test_one_pending_draft_per_target(s, trail):
    first = make(s)
    again = make(s, subject="autre")
    assert again.id == first.id and again.fields["subject"] == "Relance : AO 12"
    assert len(service.list_drafts(store=s)) == 1
    other = make(s, target="alert:2")
    assert other.id != first.id
    assert [e.action for e in trail] == ["proc_drafts.draft_created"] * 2   # the returned duplicate is not audited


def test_a_decided_target_can_get_a_new_draft(s):
    first = make(s)
    service.decide(first.id, "discarded", OFFICER, now=NOW, store=s)
    second = make(s)
    assert second.id != first.id and second.status == "pending"


def test_missing_computed_field_is_refused(s):
    fields = reminder_fields()
    del fields["days_left"]
    with pytest.raises(DraftRejected, match="days_left"):
        service.create_draft("reminder_letter", "alert:1", "t", fields, now=NOW, store=s)


def test_unknown_kind_is_refused(s):
    with pytest.raises(DraftRejected):
        service.create_draft("award_letter", "x", "t", {}, now=NOW, store=s)


def test_editable_and_required_fields_do_not_overlap():
    for kind in EDITABLE_FIELDS:
        assert not EDITABLE_FIELDS[kind] & REQUIRED_FIELDS[kind]


def test_edit_wording_bumps_version_and_keeps_history(s):
    d = make(s)
    e = service.edit_draft(d.id, {"recipient": "  Direction technique ", "extra_paragraph": "Merci."}, OFFICER,
                           now=NOW + timedelta(minutes=1), store=s)
    assert e.version == 2 and e.fields["recipient"] == "Direction technique"
    assert e.fields["days_left"] == 7 and e.status == "pending"
    history = service.get_draft(d.id, store=s).history
    assert [(h.action, h.actor, h.version) for h in history] == [("created", None, 1),
                                                                ("edited", "Responsable achats", 2)]
    assert "extra_paragraph, recipient" in history[1].note


@pytest.mark.parametrize("field", ["days_left", "due", "tender_label", "source", "level_label"])
def test_computed_fields_cannot_be_edited(s, field):
    d = make(s)
    with pytest.raises(DraftRejected, match="calculés"):
        service.edit_draft(d.id, {field: "0"}, OFFICER, now=NOW, store=s)
    assert service.get_draft(d.id, store=s).draft.version == 1


def test_edit_refuses_empty_changes_and_long_text(s):
    d = make(s)
    with pytest.raises(DraftRejected):
        service.edit_draft(d.id, {}, OFFICER, now=NOW, store=s)
    service.edit_draft(d.id, {"extra_paragraph": "x" * MAX_TEXT_LENGTH}, OFFICER, now=NOW, store=s)  # boundary
    with pytest.raises(DraftRejected):
        service.edit_draft(d.id, {"extra_paragraph": "x" * (MAX_TEXT_LENGTH + 1)}, OFFICER, now=NOW, store=s)


def test_validate_records_who_and_when_and_audits_a_confirmation(s, trail):
    d = make(s)
    v = service.decide(d.id, "validated", DG, note="OK pour envoi", now=NOW + timedelta(hours=1), store=s)
    assert (v.status, v.decided_by, v.decision_note, v.version) == ("validated", "Directeur général",
                                                                    "OK pour envoi", 2)
    actions = {e.action: e for e in trail if e.target == f"draft:{d.id}"}
    assert set(actions) == {"proc_drafts.draft_created", "proc_drafts.draft_validated"}
    validated = actions["proc_drafts.draft_validated"]
    assert validated.actor == "u-dg" and validated.validation.decision == "confirmed"
    assert validated.calculation.name == "offer_validity_j120"
    assert "OK pour envoi" not in validated.model_dump_json()   # notes and wording never go to the trail


def test_discard_is_audited_as_rejected(s, trail):
    d = make(s)
    service.decide(d.id, "discarded", OFFICER, now=NOW, store=s)
    entry = next(e for e in trail if e.action.endswith("discarded"))
    assert entry.validation.decision == "rejected"


def test_a_decided_draft_never_changes_again(s):
    d = make(s)
    service.decide(d.id, "validated", OFFICER, now=NOW, store=s)
    with pytest.raises(DraftRejected, match="déjà décidé"):
        service.edit_draft(d.id, {"recipient": "x"}, OFFICER, now=NOW, store=s)
    with pytest.raises(DraftRejected):
        service.decide(d.id, "discarded", OFFICER, now=NOW, store=s)
    with pytest.raises(DraftRejected):
        service.decide(d.id, "validated", OFFICER, now=NOW, store=s)


def test_unknown_draft(s):
    with pytest.raises(DraftNotFound):
        service.decide(42, "validated", OFFICER, now=NOW, store=s)
    assert service.get_draft(42, store=s) is None


def test_stale_version_is_refused(s):
    d = make(s)
    current = s.get(d.id)
    changed = current.model_copy(update={"version": 2})
    event = service.DraftEvent(at=NOW, action="edited", actor="x", version=2)
    assert s.save_change(changed, 1, event) is not None
    assert s.save_change(changed.model_copy(update={"version": 3}), 1, event) is None   # still expects v1


def test_naive_time_and_bad_decision_are_refused(s):
    d = make(s)
    with pytest.raises(ValueError):
        service.decide(d.id, "validated", OFFICER, now=datetime(2026, 11, 28), store=s)
    with pytest.raises(ValueError):
        service.decide(d.id, "pending", OFFICER, now=NOW, store=s)


def test_list_filters_and_limit(s):
    a = make(s, target="alert:1")
    b = make(s, target="alert:2")
    service.decide(a.id, "validated", OFFICER, now=NOW, store=s)
    assert [d.id for d in service.list_drafts(store=s)] == [b.id, a.id]
    assert [d.id for d in service.list_drafts(status="pending", store=s)] == [b.id]
    assert [d.id for d in service.list_drafts(target="alert:1", store=s)] == [a.id]
    assert [d.id for d in service.list_drafts(limit=1, store=s)] == [b.id]
    with pytest.raises(ValueError):
        service.list_drafts(limit=0, store=s)


def test_reminder_from_alert_fills_every_field_by_code(s, monkeypatch):
    from modules.proc_contracts import contract as contracts
    alert = contracts.StoredAlert(
        id=5, alert_key="12.1:j120", lot_id="12.1", n=12, milestone="j120", level="overdue",
        due=date(2026, 11, 20), days_left=-8, rule_id="offer_validity_j120", kind="contractual",
        rule_status="active", source="Tracking sheet: opening + 1 + 120 days", message="…",
        audience=["procurement_officer", "director_general"], status="new",
        first_raised_at=NOW, last_seen_at=NOW)
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [alert])
    d = service.reminder_from_alert(5, store=s)
    assert d.target == "alert:5" and d.kind == "reminder_letter"
    assert d.fields["tender_label"] == "AO 12, lot 1" and d.fields["days_left"] == -8
    assert d.fields["level_label"] == "dépassé" and d.fields["rule_kind"] == "contractuel"
    assert d.fields["legal_reference"] is None
    assert d.calculation.output == {"due": "2026-11-20", "days_left": -8}
    with pytest.raises(DraftNotFound):
        service.reminder_from_alert(6, store=s)
    resolved = alert.model_copy(update={"id": 7, "status": "resolved"})
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [resolved])
    with pytest.raises(DraftRejected):
        service.reminder_from_alert(7, store=s)


def test_health_reports_the_store(s):
    h = service.health(store=s)
    assert (h.module, h.status, h.db_schema) == ("proc_drafts", "ok", "proc_drafts")
