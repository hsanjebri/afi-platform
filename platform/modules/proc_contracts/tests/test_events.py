from datetime import date, datetime, timedelta

import pytest

from kernel.events import bus
from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import EventRejected, LifecycleEvent, ReadOnlyStore
from modules.proc_contracts.service import derive_status, list_events, record_event
from modules.proc_contracts.tests.helpers import AS_OF, lot


def ev(lot_id="12", step="evaluation_report", on=AS_OF, **kw):
    return LifecycleEvent(lot_id=lot_id, step=step, on=on, recorded_by=kw.pop("by", "Responsable achats"),
                          confirmed=kw.pop("confirmed", True), **kw)


@pytest.fixture
def repo():
    return InMemoryRepository([
        lot(12, "under_evaluation", opening=-98, sent_for_evaluation=-86),
        lot(10, "approved_waiting_signature", opening=-115, sent_for_evaluation=-107,
            evaluation_report=-70, commission_submission=-77, board_date=-64),
        lot(9, "unsuccessful", opening=-120),
        lot(30, "not_launched"),
    ])


def test_report_moves_lot_to_evaluated_and_keeps_trace(repo):
    seen = []
    bus.subscribe("proc_contracts.step_recorded", seen.append)
    try:
        rec = record_event(ev(), AS_OF, repo)
    finally:
        bus.unsubscribe("proc_contracts.step_recorded", seen.append)
    assert (rec.id, rec.status_before, rec.status_after, rec.previous) == (1, "under_evaluation", "evaluated", None)
    t = repo.lots["12"]
    assert t.status == "evaluated" and t.evaluation_report == datetime(2026, 11, 27)
    assert t.evaluation_days == 86 and t.dg_authorization_needed is None  # the DG rule is not validated (#62)
    assert list_events("12", repo) == [rec] and seen[0].payload["lot_id"] == "12"


def test_signature_closes_the_lot(repo):
    rec = record_event(ev("10", "signature_date", by="DG"), AS_OF, repo)
    assert rec.status_after == "signed" and repo.lots["10"].days_left_to_j120 is None


def test_opening_recomputes_j_milestones(repo):
    record_event(ev("30", "tuneps_insertion", on=AS_OF - timedelta(days=40)), AS_OF, repo)
    record_event(ev("30", "opening", on=AS_OF - timedelta(days=5)), AS_OF, repo)
    t = repo.lots["30"]
    assert t.status == "opened" and t.j120.date() == date(2027, 3, 23)   # 22/11 + 121
    assert t.j60.date() == date(2027, 1, 22) and t.days_left_to_j120 == 116


@pytest.mark.parametrize("kwargs,msg", [
    ({"confirmed": False}, "confirmation humaine"),
    ({"by": "  "}, "recorded_by"),
    ({"on": AS_OF + timedelta(days=1)}, "date future"),
    ({"lot_id": "999"}, "lot inconnu"),
    ({"lot_id": "9", "step": "opening"}, "infructueux"),
    ({"step": "sent_for_evaluation", "on": AS_OF - timedelta(days=86)}, "déjà enregistrée au"),
    ({"step": "sent_for_evaluation", "on": AS_OF - timedelta(days=80)}, "correction=true"),
    ({"step": "sent_for_evaluation", "on": AS_OF - timedelta(days=80), "correction": True}, "exige une note"),
])
def test_rejections_write_nothing(repo, kwargs, msg):
    before = repo.list_lots()
    with pytest.raises(EventRejected, match=msg):
        record_event(ev(**kwargs), AS_OF, repo)
    assert repo.list_lots() == before and repo.events == []


def test_correction_with_note_and_order_flags(repo):
    rec = record_event(ev("12", "sent_for_evaluation", on=AS_OF - timedelta(days=80), correction=True,
                          note="date du bordereau d'envoi"), AS_OF, repo)
    assert rec.previous == AS_OF - timedelta(days=86) and rec.correction and rec.note == "date du bordereau d'envoi"
    # commission recorded before the report: allowed (seen in AFI data) but flagged
    rec2 = record_event(ev("12", "commission_submission"), AS_OF, repo)
    assert rec2.status_after == "at_commission"
    assert any(f.startswith("missing_earlier_steps:") and "evaluation_report" in f for f in rec2.flags)
    rec3 = record_event(ev("10", "board_date", on=AS_OF - timedelta(days=80), correction=True, note="pv"),
                        AS_OF, repo)
    assert "before_previous_step" in rec3.flags


def test_json_store_is_read_only(repo):
    with pytest.raises(ReadOnlyStore):
        JsonRepository().apply_event(repo.lots["12"], None)
    assert JsonRepository().list_events() == []


def test_derive_status_published_vs_opened():
    assert derive_status(lot(1, "published", opening=1), AS_OF) == "published"
    assert derive_status(lot(1, "published", opening=0), AS_OF) == "opened"


def test_derive_status_matches_afi_importer_on_every_lot():
    from modules.proc_contracts.contract import list_tenders
    for t in list_tenders():
        assert derive_status(t, AS_OF) == t.status, t.id
