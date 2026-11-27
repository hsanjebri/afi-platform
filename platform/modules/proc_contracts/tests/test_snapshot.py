from datetime import date, timedelta

from modules.proc_contracts.contract import snapshot_as_of
from modules.proc_contracts.tests.helpers import AS_OF, lot

PAST = AS_OF - timedelta(days=30)  # snapshot day used below (offsets are from AS_OF)


def test_later_steps_and_linked_fields_are_hidden():
    t = lot(1, "approved_waiting_signature", opening=-120, sent_for_evaluation=-110, evaluation_report=-60,
            commission_submission=-50, board_date=-20, commission_opinion="Approuvé", board_opinion="Approuvé",
            awardee="X", amount_tnd=1000.0, tuneps_insertion=-150)
    (s,) = snapshot_as_of([t], PAST)            # 30 days ago: commission done, board not yet
    assert s.board_date is None and s.board_opinion is None and s.awardee is None and s.amount_tnd is None
    assert s.commission_submission is not None and s.commission_opinion == "Approuvé"
    assert s.status == "at_commission"
    assert s.days_left_to_j120 == (t.j120.date() - PAST).days
    assert t.board_date is not None              # input untouched


def test_announced_opening_is_kept():
    t = lot(2, "opened", tuneps_insertion=-40, opening=-10)
    (s,) = snapshot_as_of([t], PAST)             # inserted on TUNEPS, opening still to come
    assert s.opening == t.opening and s.status == "published" and s.j120 == t.j120


def test_not_inserted_yet_becomes_not_launched():
    t = lot(3, "under_evaluation", tuneps_insertion=-20, opening=-5, sent_for_evaluation=-1)
    (s,) = snapshot_as_of([t], PAST)
    assert s.status == "not_launched" and s.opening is None and s.j120 is None and s.tuneps_insertion is None


def test_unsuccessful_only_once_decided():
    t = lot(4, "unsuccessful", tuneps_insertion=-150, opening=-120, sent_for_evaluation=-110,
            commission_submission=-10)
    assert snapshot_as_of([t], PAST)[0].status == "under_evaluation"   # decision not taken yet
    assert snapshot_as_of([t], AS_OF)[0].status == "unsuccessful"


def test_synthetic_snapshot_on_15_july():
    from modules.proc_contracts.contract import list_tenders
    # Day offsets from the reference date 2026-11-27: 2026-07-15 is -135. A lot is launched on that day only if its
    # TUNEPS insertion (opening - 20) is on or before -135, i.e. opening <= -115: lots 106 to 113, 115 and 116.
    snap = {t.id: t for t in snapshot_as_of(list_tenders(), date(2026, 7, 15))}
    # 106 to 110: openings (-116 to -127) are after -135, so still announced.
    for i in ("106", "107", "108", "109", "110"):
        assert snap[i].status == "published"
    # 111.x: sent at -150, report at -100 not yet known: still under evaluation.
    assert snap["111.1"].status == snap["111.2"].status == "under_evaluation"
    # 113: submission at -100 not yet known, so not yet unsuccessful either.
    assert snap["113"].status == "under_evaluation"
    # 112 and 116: boards at -130 are after -135: not yet held, so at the commission.
    assert snap["112"].status == snap["116"].status == "at_commission"
    # 115: board at -160 and signature at -150 are both before -135: signed, board and amount kept.
    assert snap["115"].status == "signed"
    assert snap["115"].board_date is not None and snap["115"].amount_tnd == 85500.5
    # Not launched on that day (insertion after -135, or none): 118 (opening -95), 101, 117 (-80).
    assert snap["118"].status == "not_launched"
    for i in ("112", "113", "116", "111.1", "111.2"):
        assert snap[i].board_date is None and snap[i].amount_tnd is None


def test_synthetic_snapshot_today_changes_nothing():
    from modules.proc_contracts.contract import list_tenders
    lots = list_tenders()
    assert snapshot_as_of(lots, AS_OF) == lots
