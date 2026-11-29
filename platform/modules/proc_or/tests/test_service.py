from datetime import date

import pytest

from modules.proc_contracts.contract import PlanItem
from modules.proc_or import service
from modules.proc_or.contract import (
    SOLVED_STATUSES,
    ORSettings,
    ORSettingsChanges,
    ScheduleRequest,
    Session,
    WhatIfRequest,
)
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


# ---- synthetic portfolio (JSON source, as of 2026-11-27) ----------------------
@pytest.fixture(scope="module")
def ctx():
    return service.build_context(ORSettings())


def test_synthetic_risks(ctx):
    risks = {r.lot_id: r for r in service.open_lot_risks(ORSettings(), ctx)[0]}
    # J120 = opening + 121 days; day 0 = 2026-11-27. Openings -124, -126, -127, -160 give J120 at
    # -3 (108), -5 (109), -6 (110), -39 (111.x): all before today, so risk is 1.0 without simulation.
    for lid in ("108", "109", "110", "111.1", "111.2"):
        assert risks[lid].risk == 1.0 and "expired" in risks[lid].flags
    # 117: board done at -2 (as_of clamps it to 0); signature = 0 + U{3..15} <= 15 < J120 (-80 + 121 = +41).
    assert risks["117"].risk == 0.0
    # 106: board done at -3, J120 = -116 + 121 = +5. Signature = max(-3, 0) + delay, delay uniform on the
    # 13 whole days 3..15 (signature_delay_days=(3, 15)); it passes J120 when delay > 5, i.e. 6..15 = 10 of 13.
    assert risks["106"].risk == pytest.approx(10 / 13, abs=0.015)


def test_synthetic_tender_risk_aggregates_lots(ctx):
    tr = service.tender_risk(104, ORSettings(), ctx)
    assert len(tr.lots) == 3 and tr.risk == max(r.risk for r in tr.lots)
    assert tr.run.label == "simulé" and tr.run.n_runs == 10_000
    assert any("Signature après CA" in a for a in tr.run.assumptions)
    # only 116 has a step dated before the previous one (report -175 before sent -170)
    assert [a.n for a in tr.run.data_anomalies] == [116]
    assert service.tender_risk(999, ORSettings(), ctx) is None


def test_synthetic_schedule(ctx):
    res = service.schedule(ScheduleRequest(), ctx)
    assert res.solver_status == "OPTIMAL"
    ids = {a.lot_id for a in res.assignments}
    # 106, 110, 117 already have a board date (not in the pool); 114 awaits the board with J120 at +51
    assert not ({"106", "110", "117"} & ids) and "114" in ids
    for load in res.session_load:
        assert load.used <= load.capacity


def test_synthetic_schedule_carries_the_current_practice(ctx):
    """#75: the same pool planned first come, first served, for the session planner screen."""
    res = service.schedule(ScheduleRequest(), ctx)
    cur = res.current_practice
    assert cur is not None and cur.label == "simulé" and cur.rule.startswith("Premier arrivé, premier servi")
    assert [a.lot_id for a in cur.assignments] == [a.lot_id for a in res.assignments]
    for load in cur.session_load:
        assert load.used <= load.capacity
    # the optimiser never loses more weight to expiry than the current practice (it minimises that first)
    assert res.expired_weight_kdt <= cur.expired_weight_kdt
    expired_now = {a.lot_id for a in cur.assignments if a.expired}
    expired_opt = {a.lot_id for a in res.assignments if a.expired}
    assert set(cur.saved_by_optimisation) == expired_now - expired_opt
    assert set(cur.lost_by_optimisation) == expired_opt - expired_now
    assert cur.expired_count == len(expired_now)


def test_what_if_identical_settings_changes_nothing():
    res = service.what_if(WhatIfRequest())
    assert all(d.delta in (0, None) for d in res.lots)
    assert res.saved_by_risk == [] and res.saved_by_schedule == []
    assert res.expected_expirations_old == res.expected_expirations_new


def test_what_if_extra_board_and_capped_evaluation_saves_118():
    req = WhatIfRequest(changes=ORSettingsChanges(
        evaluation_max_days=30, extra_board_sessions=[Session(date=date(2026, 12, 11), capacity=10)]))
    res = service.what_if(req)
    by_id = {d.lot_id: d for d in res.lots}
    # 118: report at -60, J120 = -95 + 121 = +26. Commission at the first session (+7), board at least 7 days
    # later; default board calendar is anchored on the last past board (117, day -2) + 28 = +26, then signature
    # >= 3 days later: always after J120, so base risk is 1.0.
    assert by_id["118"].old_risk >= 0.95
    # With a board on +14 (12-11): signature = 14 + U{3..15} = 17..29, after J120 only for 27..29 = 3 of 13.
    assert by_id["118"].new_risk == pytest.approx(3 / 13, abs=0.02)
    assert by_id["118"].new_risk < by_id["118"].old_risk
    # saved_by_risk: old risk >= 0.5 > new risk. saved_by_schedule: the old plan seats it on +26 (+9 median
    # signature delay > J120) so it expires, the new plan seats it on +14 (+14+9 = 23 <= 26) so it does not.
    assert by_id["118"].saved and "118" in res.saved_by_risk
    assert "118" in res.saved_by_schedule
    assert res.expected_expirations_new < res.expected_expirations_old


# ---- the schedule date and the solved statuses ---------------------------------
def _spy_build_context(monkeypatch):
    """Wrap build_context so the schedule runs on an empty portfolio and the calls are recorded."""
    real = service.build_context
    calls = []

    def spy(s, lots=None, plan=None, as_of=None):
        calls.append(as_of)
        return real(s, lots=[], plan=[], as_of=as_of)

    monkeypatch.setattr(service, "build_context", spy)
    return calls


def test_schedule_uses_the_request_date(monkeypatch):
    other_today = date(2030, 1, 15)
    monkeypatch.setattr(service, "get_settings", lambda: type("S", (), {"today": lambda self: other_today})())
    request_day = date(2026, 12, 3)
    calls = _spy_build_context(monkeypatch)
    res = service.schedule(ScheduleRequest(as_of=request_day))
    assert calls == [request_day]
    assert res.run.as_of == request_day != other_today


def test_schedule_without_date_keeps_settings_today(monkeypatch):
    calls = _spy_build_context(monkeypatch)
    monkeypatch.setattr(service, "get_settings", lambda: type("S", (), {"today": lambda self: date(2031, 2, 1)})())
    res = service.schedule(ScheduleRequest())
    assert calls == [None]
    assert res.run.as_of == date(2031, 2, 1)


def test_save_all_uses_the_given_date(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: type("S", (), {"today": lambda self: date(2030, 1, 15)})())
    request_day = date(2026, 12, 3)
    calls = _spy_build_context(monkeypatch)
    assert service.save_all(0.5, ORSettings(), as_of=request_day) == []
    assert calls == [request_day]
    calls.clear()
    service.save_all(0.5, ORSettings())
    assert calls == [None]                                      # no date: today of the settings, as before


def test_solved_statuses_are_optimal_and_feasible():
    assert SOLVED_STATUSES == frozenset({"OPTIMAL", "FEASIBLE"})
    assert isinstance(SOLVED_STATUSES, frozenset)
