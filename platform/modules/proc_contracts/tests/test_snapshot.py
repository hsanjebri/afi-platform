from datetime import date, timedelta

import pytest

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


@pytest.mark.afi_data
def test_real_data_tenders_1_to_5_on_15_july():
    from modules.proc_contracts.contract import list_tenders
    snap = {t.id: t for t in snapshot_as_of(list_tenders(), date(2026, 7, 15)) if t.n <= 5}
    assert snap["1"].status == snap["2"].status == "at_commission"
    assert snap["3"].status == "evaluated"
    assert snap["5"].status == "under_evaluation"
    assert {t.status for i, t in snap.items() if i.startswith("4.")} == {"under_evaluation"}
    assert all(t.board_date is None and t.amount_tnd is None for t in snap.values())


@pytest.mark.afi_data
def test_real_data_snapshot_today_changes_nothing():
    from modules.proc_contracts.contract import list_tenders
    lots = list_tenders()
    assert snapshot_as_of(lots, AS_OF) == lots
