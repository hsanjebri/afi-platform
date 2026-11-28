from datetime import date

import numpy as np
import pytest

from modules.proc_or.contract import ORSettings, Session
from modules.proc_or.durations import observed_durations
from modules.proc_or.risk import critical_path, lot_risk
from modules.proc_or.simulate import N_STEPS, Calendars, simulate_lot
from modules.proc_or.tests.helpers import AS_OF, lot

EMPIRICAL = ORSettings(use_session_calendars=False)
SAMPLES = {"opening": np.array([30]), "sent_for_evaluation": np.array([5]),
           "evaluation_report": np.array([10, 20, 50, 60]), "commission_submission": np.array([10]),
           "board_date": np.array([10]), "signature_date": np.array([], dtype=np.int64)}


def test_durations_dedupe_lots_and_exclude_negatives():
    lots = [lot(1, "evaluated", 1, opening=-50, sent_for_evaluation=-40, evaluation_report=-20),
            lot(1, "evaluated", 2, opening=-50, sent_for_evaluation=-40, evaluation_report=-20),
            lot(2, "at_commission", opening=-60, sent_for_evaluation=-50, evaluation_report=-30,
                commission_submission=-35)]
    samples, anomalies = observed_durations(lots)
    assert samples["evaluation_report"].tolist() == [20, 20]  # tender 1 counted once, plus tender 2
    assert len(samples["commission_submission"]) == 0
    assert [(a.n, a.step, a.days) for a in anomalies] == [(2, "commission_submission", -5)]


def test_same_seed_same_numbers():
    t = lot(1, "under_evaluation", opening=-30, sent_for_evaluation=-25)
    a = lot_risk(t, AS_OF, EMPIRICAL, SAMPLES, None)
    b = lot_risk(t, AS_OF, EMPIRICAL, SAMPLES, None)
    assert a == b and a.simulated and a.label == "simulé"


def test_signature_only_exact_probability():
    # approved, J120 in 6 days, signature ~ U{3..15} from today -> P(late) = 9/13
    t = lot(10, "approved_waiting_signature", j120=6, opening=-115, sent_for_evaluation=-107,
            evaluation_report=-70, commission_submission=-70, board_date=-64)
    r = lot_risk(t, AS_OF, EMPIRICAL, SAMPLES, None)
    assert r.risk == pytest.approx(9 / 13, abs=0.015)
    assert r.current_step == "signature_date"


def test_far_deadline_zero_and_past_deadline_one():
    far = lot(1, "approved_waiting_signature", j120=100, opening=-21, board_date=-1)
    assert lot_risk(far, AS_OF, EMPIRICAL, SAMPLES, None).risk == 0.0
    past = lot(2, "approved_waiting_signature", j120=-1, opening=-122, board_date=-30)
    r = lot_risk(past, AS_OF, EMPIRICAL, SAMPLES, None)
    assert r.risk == 1.0 and not r.simulated and r.flags == ["expired"]


def test_j120_today_is_not_expired_yet():
    t = lot(1, "approved_waiting_signature", j120=0, opening=-121, board_date=-10)
    r = lot_risk(t, AS_OF, EMPIRICAL, SAMPLES, None)
    assert r.simulated and r.risk == 1.0  # signature needs >= 3 days


def test_closed_lots_not_scored():
    for status in ("unsuccessful", "signed", "not_launched"):
        r = lot_risk(lot(1, status, opening=-10), AS_OF, EMPIRICAL, SAMPLES, None)
        assert r.risk is None and r.flags == ["not_open"]


def _report_days(t, s=EMPIRICAL, samples=SAMPLES, cal=None):
    u = np.random.default_rng(0).random((N_STEPS, 2000))
    sim = simulate_lot(t, AS_OF, s, samples, cal, u)
    return sim, sim.days["evaluation_report"]


def test_in_progress_step_conditioned_on_elapsed():
    t = lot(1, "under_evaluation", opening=-50, sent_for_evaluation=-40)  # 40 days elapsed
    sim, days = _report_days(t)
    assert set(days.tolist()) == {10, 20}  # 50 - 40, 60 - 40
    assert sim.elapsed_days == 40 and "beyond_observed_history" not in sim.flags


def test_beyond_history_remaining_uniform_to_median():
    t = lot(1, "under_evaluation", opening=-110, sent_for_evaluation=-100)  # longer than max (60)
    sim, days = _report_days(t)
    assert "beyond_observed_history" in sim.flags
    assert days.min() == 0 and days.max() == 35  # median of [10, 20, 50, 60] = 35


def test_evaluation_levers():
    t = lot(1, "under_evaluation", j120=40, opening=-81, sent_for_evaluation=-5)
    risks = [lot_risk(t, AS_OF, EMPIRICAL.model_copy(update={"evaluation_factor": f}), SAMPLES, None).risk
             for f in (0.5, 1.0, 1.5)]
    assert risks[0] <= risks[1] <= risks[2] and risks[0] < risks[2]
    # cap below elapsed: the evaluation closes today
    capped = EMPIRICAL.model_copy(update={"evaluation_max_days": 30})
    _, days = _report_days(lot(2, "under_evaluation", opening=-50, sent_for_evaluation=-40), capped)
    assert set(days.tolist()) == {0}


def test_session_snapping():
    s = ORSettings(commission_sessions=[Session(date=date(2026, 12, 4), capacity=5)],
                   board_sessions=[Session(date=date(2026, 12, 10), capacity=5),
                                   Session(date=date(2026, 12, 20), capacity=5)],
                   commission_prep_days=3, board_lead_days=7)
    cal = Calendars.from_settings(s, AS_OF)
    t = lot(1, "evaluated", opening=-60, sent_for_evaluation=-50, evaluation_report=-1)
    sim = simulate_lot(t, AS_OF, s, SAMPLES, cal, np.full((N_STEPS, 3), 0.5))
    assert sim.days["commission_submission"].tolist() == [7] * 3   # 2026-12-04
    assert sim.days["board_date"].tolist() == [23] * 3             # 12-04 + 7 > 12-10 -> 12-20
    # no session left after the ready date -> empirical fallback and flag
    late = lot(2, "evaluated", opening=-60, sent_for_evaluation=-50, evaluation_report=10)
    sim2 = simulate_lot(late, AS_OF, s, SAMPLES, cal, np.full((N_STEPS, 1), 0.5))
    assert "beyond_commission_calendar" in sim2.flags


def test_critical_path_projection_and_slack():
    t = lot(1, "under_evaluation", j120=30, opening=-91, sent_for_evaluation=-40)
    cp = critical_path(t, AS_OF, EMPIRICAL, SAMPLES, None)
    # u = 0.5: remaining eval from {50, 60} -> 60 - 40 = 20; +10 commission; +10 board; +9 signature
    assert cp.projected_signature == date(2027, 1, 15)  # day 49
    assert cp.slack_days == 30 - 49
    assert cp.critical_path[0] == "opening" and cp.critical_path[-1] == "signature_date"
    assert [p.source for p in cp.steps] == ["missing", "actual", "actual", "projected", "projected",
                                            "projected", "projected"]
    report = cp.steps[3]
    assert report.latest_date == date(2026, 11, 28) and report.slack_days == 1 - 20
    assert cp.steps[1].latest_date is None  # past steps carry no slack
    assert cp.remaining_bottleneck_step == "evaluation_report"


def test_published_lot_without_opening_or_j120_is_not_scored():
    r = lot_risk(lot(1, "published", tuneps_insertion=-5), AS_OF, EMPIRICAL, SAMPLES, None)
    assert r.risk is None and r.simulated is False
    assert r.flags == ["missing_j120"]
    assert r.risk_display == "—" and r.signature_p50 is None


def test_open_lot_without_any_date_is_not_scored():
    r = lot_risk(lot(1, "opened"), AS_OF, EMPIRICAL, SAMPLES, None)
    assert r.risk is None and r.simulated is False
    assert r.flags == ["missing_j120", "missing_step_dates"]


def test_open_lot_with_j120_but_no_step_date_is_not_scored():
    r = lot_risk(lot(1, "opened", j120=30), AS_OF, EMPIRICAL, SAMPLES, None)
    assert r.risk is None and r.simulated is False
    assert r.flags == ["missing_step_dates"]


def test_missing_date_checks_run_after_expired_and_not_open():
    expired = lot_risk(lot(1, "opened", j120=-1), AS_OF, EMPIRICAL, SAMPLES, None)
    assert expired.risk == 1.0 and expired.flags == ["expired"]
    closed = lot_risk(lot(2, "signed"), AS_OF, EMPIRICAL, SAMPLES, None)
    assert closed.risk is None and closed.flags == ["not_open"]


def test_j120_today_with_a_step_date_is_scored():
    t = lot(1, "approved_waiting_signature", j120=0, opening=-121, board_date=-10)
    r = lot_risk(t, AS_OF, EMPIRICAL, SAMPLES, None)
    assert r.simulated is True and isinstance(r.risk, float)
    assert not any(f.startswith("missing_") for f in r.flags)
