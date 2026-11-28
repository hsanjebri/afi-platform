"""Lots without a J120 or without any step date are reported, never raised on, and never block the others."""
from modules.proc_or import service
from modules.proc_or.contract import ORSettings, ScheduleRequest, WhatIfRequest
from modules.proc_or.risk import lot_risk
from modules.proc_or.save import save_lot
from modules.proc_or.tests.helpers import AS_OF, lot

S = ORSettings(n_runs=500)

DATED_EVAL = lot(1, "under_evaluation", opening=-30, sent_for_evaluation=-10)
DATED_COMMISSION = lot(2, "at_commission", opening=-100, sent_for_evaluation=-60, evaluation_report=-40)
P1 = lot(3, "published", tuneps_insertion=-5)                       # step date, no opening, no J120
P2 = lot(4, "opened")                                               # no date at all
P3 = lot(5, "under_evaluation")                                     # schedule pool, no J120
P4 = lot(6, "under_evaluation", j120=30)                            # schedule pool, J120 but no step date
P5 = lot(7, "approved_waiting_signature", board_date=-3)            # not in the pool, no J120
PORTFOLIO = [DATED_EVAL, DATED_COMMISSION, P1, P2, P3, P4, P5]
DATED_IDS = {"1", "2"}
FLAGS = {"3": ["missing_j120"], "4": ["missing_j120", "missing_step_dates"],
         "5": ["missing_j120", "missing_step_dates"], "6": ["missing_step_dates"], "7": ["missing_j120"]}


def ctx(lots=None):
    return service.build_context(S, lots=PORTFOLIO if lots is None else lots, plan=[], as_of=AS_OF)


def test_open_lot_risks_reports_undated_lots_and_scores_the_rest():
    risks, _ = service.open_lot_risks(S, ctx())
    by_id = {r.lot_id: r for r in risks}
    assert sorted(by_id) == sorted(DATED_IDS | set(FLAGS)) and len(risks) == len(by_id)
    for lid, flags in FLAGS.items():
        assert by_id[lid].risk is None and by_id[lid].simulated is False and by_id[lid].flags == flags
    for lid in DATED_IDS:
        assert isinstance(by_id[lid].risk, float) and by_id[lid].simulated is True


def test_scored_lots_match_direct_computation_on_same_context():
    c = ctx()
    by_id = {r.lot_id: r for r in service.open_lot_risks(S, c)[0]}
    for t in PORTFOLIO:
        if t.id in DATED_IDS:
            assert by_id[t.id] == lot_risk(t, c.as_of, c.settings, c.samples, c.cal)


def test_tender_risk_with_an_undated_lot():
    a = lot(10, "under_evaluation", 1, opening=-30, sent_for_evaluation=-10)
    b = lot(10, "under_evaluation", 2)
    tr = service.tender_risk(10, S, ctx([a, b]))
    assert len(tr.lots) == 2
    scored = [r for r in tr.lots if r.risk is not None]
    assert len(scored) == 1 and tr.risk == scored[0].risk


def test_save_lot_undated_is_missing_dates():
    c = ctx()
    res = save_lot(P4, c.as_of, c.settings, c.samples, c.cal, 0.5, [])
    assert res.status == "missing_dates" and res.flags == ["missing_step_dates"]
    assert res.options == [] and res.evaluated_scenarios == 0 and res.current_risk is None


def test_save_all_lists_undated_lots():
    c = ctx()
    risks = {r.lot_id: r.risk for r in service.open_lot_risks(S, c)[0] if r.risk is not None}
    high, low = max(risks, key=risks.get), min(risks, key=risks.get)
    assert risks[low] < risks[high]
    out = {r.lot_id: r for r in service.save_all(risks[high], S, c)}   # threshold == risk: included (>=)
    assert high in out and low not in out
    for lid, flags in FLAGS.items():
        assert out[lid].status == "missing_dates" and out[lid].flags == flags


def test_save_tender_with_an_undated_lot():
    a = lot(10, "under_evaluation", 1, opening=-30, sent_for_evaluation=-10)
    b = lot(10, "under_evaluation", 2)
    res = {r.lot_id: r for r in service.save_tender(10, 0.99, S, ctx([a, b]))}
    assert res["10.1"].status == "already_safe"
    assert res["10.2"].status == "missing_dates" and res["10.2"].flags == ["missing_j120", "missing_step_dates"]


def test_schedule_leaves_undated_lots_out_by_id():
    res = service.schedule(ScheduleRequest(settings=S), ctx())
    # NEEDS_BOARD also holds published/opened lots, so P1 and P2 are in the pool too
    assert set(res.missing_dates) == {"3", "4", "5", "6"}
    assigned = {a.lot_id for a in res.assignments}
    assert not ({"3", "4", "5", "6"} & assigned) and "1" in assigned


def test_schedule_with_every_pool_lot_undated():
    res = service.schedule(ScheduleRequest(settings=S), ctx([P3, P4]))
    assert res.assignments == [] and set(res.missing_dates) == {"5", "6"} and res.solver_status == "OPTIMAL"


def test_what_if_with_undated_lots():
    c = ctx()
    res = service.what_if(WhatIfRequest(base=S), lots=PORTFOLIO, plan=[], as_of=AS_OF)
    by_id = {d.lot_id: d for d in res.lots}
    expected = {r.lot_id: r.flags for r in service.open_lot_risks(S, c)[0]}
    for lid, flags in FLAGS.items():
        assert by_id[lid].delta is None and by_id[lid].saved is False and by_id[lid].flags == expected[lid] == flags
    for lid in DATED_IDS:
        assert by_id[lid].flags == []
    for sched in (res.old_schedule, res.new_schedule):
        assert {"5", "6"} <= set(sched.missing_dates)


def test_not_open_and_expired_unchanged():
    signed = lot(20, "signed")
    expired = lot(21, "under_evaluation", j120=-1)
    c = ctx([signed, expired])
    risks = {r.lot_id: r for r in service.open_lot_risks(S, c)[0]}
    assert "20" not in risks
    assert risks["21"].risk == 1.0 and "expired" in risks["21"].flags
    assert save_lot(expired, c.as_of, c.settings, c.samples, c.cal, 0.5, []).status == "expired"
