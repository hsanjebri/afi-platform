from datetime import date

import pytest

from modules.proc_contracts.contract import PlanItem
from modules.proc_or import service
from modules.proc_or.contract import ORSettings, ORSettingsChanges, ScheduleRequest, Session, WhatIfRequest
from modules.proc_or.tests.helpers import AS_OF, lot


def test_weights_sources():
    lots = [lot(1, "approved_waiting_signature", opening=-10), lot(2, "under_evaluation", 1, opening=-10),
            lot(2, "under_evaluation", 2, opening=-10), lot(3, "opened", opening=-1)]
    lots[0].amount_tnd, lots[0].object = 250_000.0, "x"
    lots[1].object = lots[2].object = "أشغال تهيئة المنطقة الصناعية"
    lots[3].object = "شيء مختلف تماما"
    plan = [PlanItem(id="tender-9", n=9, kind="tender", object="أشغال تهيئة المنطقة الصناعية",
                     estimated_cost_kdt=1000)]
    w = service.lot_weights(lots, plan)
    assert w["1"] == (250, "contract_amount")
    assert w["2.1"][0] == 500 and w["2.1"][1].startswith("plan_estimate:tender-9")  # split over 2 lots
    assert w["3"] == (250, "median_known_amounts")


def test_default_calendars():
    s = ORSettings()
    comm = service.default_commission_sessions(s, AS_OF)
    assert comm[0].date == date(2026, 12, 4) and (comm[1].date - comm[0].date).days == 14
    board = service.default_board_sessions(s, AS_OF, date(2026, 9, 24))
    assert board[0].date == date(2026, 12, 17) and all(b.date > AS_OF for b in board)


def test_apply_changes_merges_sessions_and_capacity():
    base = ORSettings(board_sessions=[Session(date=date(2026, 12, 17), capacity=10)], commission_sessions=[])
    req = WhatIfRequest(changes=ORSettingsChanges(
        board_capacity=2, evaluation_max_days=30,
        extra_board_sessions=[Session(date=date(2026, 12, 11), capacity=4)]))
    new = service.apply_changes(base, req)
    assert [(x.date.day, x.capacity) for x in new.board_sessions] == [(11, 4), (17, 2)]
    assert new.evaluation_max_days == 30 and base.evaluation_max_days is None


# ---- real AFI data (JSON source, as of 2026-11-27) ----------------------------
@pytest.fixture(scope="module")
def ctx():
    return service.build_context(ORSettings())


@pytest.mark.afi_data
def test_real_data_risks(ctx):
    risks = {r.lot_id: r for r in service.open_lot_risks(ORSettings(), ctx)[0]}
    for lid in ("1", "2", "3", "5", "6", "7", "8", "4.1"):
        assert risks[lid].risk == 1.0 and "expired" in risks[lid].flags
    assert risks["10"].risk == pytest.approx(9 / 13, abs=0.015)
    assert risks["11.1"].risk == 1.0 and "beyond_observed_history" in risks["11.1"].flags
    assert risks["12"].risk > 0.95
    assert risks["15.1"].risk == 0.0


@pytest.mark.afi_data
def test_real_data_tender_risk_aggregates_lots(ctx):
    tr = service.tender_risk(11, ORSettings(), ctx)
    assert len(tr.lots) == 3 and tr.risk == max(r.risk for r in tr.lots)
    assert tr.run.label == "simulé" and tr.run.n_runs == 10_000
    assert any("Signature après CA" in a for a in tr.run.assumptions)
    assert [a.n for a in tr.run.data_anomalies] == [10]
    assert service.tender_risk(999, ORSettings(), ctx) is None


@pytest.mark.afi_data
def test_real_data_schedule(ctx):
    res = service.schedule(ScheduleRequest(), ctx)
    assert res.solver_status == "OPTIMAL"
    ids = {a.lot_id for a in res.assignments}
    assert {"11.1", "12", "14.2", "16"} <= ids and "10" not in ids  # 10 is past the board
    for load in res.session_load:
        assert load.used <= load.capacity


@pytest.mark.afi_data
def test_what_if_identical_settings_changes_nothing():
    res = service.what_if(WhatIfRequest())
    assert all(d.delta in (0, None) for d in res.lots)
    assert res.saved_by_risk == [] and res.saved_by_schedule == []
    assert res.expected_expirations_old == res.expected_expirations_new


@pytest.mark.afi_data
def test_what_if_extra_board_and_capped_evaluation_saves_12():
    req = WhatIfRequest(changes=ORSettingsChanges(
        evaluation_max_days=30, extra_board_sessions=[Session(date=date(2026, 12, 11), capacity=10)]))
    res = service.what_if(req)
    by_id = {d.lot_id: d for d in res.lots}
    assert by_id["12"].saved and by_id["12"].new_risk == pytest.approx(6 / 13, abs=0.02)
    assert by_id["11.1"].new_risk == 1.0  # J120 12-09 is before the earliest board (12-11)
    assert "12" in res.saved_by_schedule
    assert res.expected_expirations_new < res.expected_expirations_old
