from datetime import date, timedelta

import pytest

from modules.proc_or import backtest as bt
from modules.proc_or.contract import ORSettings, Session
from modules.proc_or.tests.helpers import AS_OF, d, lot

AS_OF_PAST = AS_OF - timedelta(days=30)        # backtest day; AS_OF is the truth date
EMPIRICAL = ORSettings(use_session_calendars=False)


def approved(n, j120, signed=None, **kw):
    t = lot(n, "signed" if signed is not None else "approved_waiting_signature", j120=j120,
            tuneps_insertion=-200, opening=-150, board_date=-40, **kw)
    return t.model_copy(update={"signature_date": d(signed)}) if signed is not None else t


@pytest.mark.parametrize("signed,j120,expected", [
    (-5, -5, "on_time"),      # signed on J120
    (-4, -5, "expired"),      # signed the day after
    (None, 0, "open"),        # unsigned, J120 is the truth date itself
    (None, -1, "expired"),    # unsigned, J120 passed
])
def test_outcome_rules(signed, j120, expected):
    assert bt.outcome_of(approved(1, j120, signed), AS_OF)[0] == expected


def test_unsuccessful_outcome():
    t = lot(1, "unsuccessful", j120=10, tuneps_insertion=-200, opening=-111)
    assert bt.outcome_of(t, AS_OF) == ("unsuccessful", "lot infructueux")


def test_brier_and_confusion_exact():
    lots = [
        approved(1, j120=100, signed=-5),   # far J120 on the backtest day -> risk 0; signed in time
        approved(2, j120=-29),              # J120 the day after the backtest day -> risk 1; expired
        approved(3, j120=-10),              # risk 0 on the backtest day, yet expired: a miss
        lot(4, "unsuccessful", j120=60, tuneps_insertion=-200, opening=-61, sent_for_evaluation=-50,
            commission_submission=-10),     # unsuccessful: excluded from the score
        lot(5, "opened", tuneps_insertion=-20, opening=-1),   # not launched on the backtest day
    ]
    res = bt.backtest([1, 2, 3, 4, 5], AS_OF_PAST, AS_OF, EMPIRICAL, lots=lots)
    risks = {r.lot_id: (r.predicted_risk, r.outcome) for r in res.rows}
    assert risks["1"] == (0.0, "on_time") and risks["2"] == (1.0, "expired") and risks["3"] == (0.0, "expired")
    assert risks["4"][1] == "unsuccessful" and res.not_open == ["5"]
    assert res.brier_score == pytest.approx(1 / 3, abs=1e-4)
    c = res.confusion
    assert (c.warned_expired, c.warned_on_time, c.missed_expired, c.quiet_on_time) == (1, 0, 1, 1)
    assert res.label == "simulé" and res.rows[1].risk_display == "> 99 % (simulé)"


def test_as_of_after_truth_is_rejected():
    with pytest.raises(ValueError):
        bt.backtest([1], AS_OF, AS_OF - timedelta(days=1), EMPIRICAL, lots=[])


def test_no_scored_rows_gives_no_brier():
    assert bt.score([])[0] is None


# ---- real AFI data: tenders 1-5 replayed on 2026-07-15 -------------------------
@pytest.mark.afi_data
def test_real_data_backtest_rows_and_outcomes():
    from modules.proc_or.contract import backtest
    res = backtest([1, 2, 3, 4, 5], date(2026, 7, 15), date(2026, 11, 27))
    outcomes = {r.lot_id: r.outcome for r in res.rows}
    assert len(res.rows) == 14 and res.not_open == []
    assert [k for k, v in outcomes.items() if v == "unsuccessful"] == ["4.3", "4.5", "4.6", "4.7", "4.9"]
    assert sum(v == "expired" for v in outcomes.values()) == 9
    assert {r.status_at_as_of for r in res.rows if r.n == 4} == {"under_evaluation"}
    assert "board_date" in res.run.thin_steps and res.label == "simulé"
    assert backtest([1, 2, 3, 4, 5], date(2026, 7, 15), date(2026, 11, 27)) == res   # deterministic


@pytest.mark.afi_data
def test_real_data_calendar_assumption_decides_the_backtest():
    """Documented finding: the default 28-day board calendar misses every expiry in July;
    the real board date (2026-09-24) catches every one."""
    from modules.proc_or.contract import backtest
    default = backtest([1, 2, 3, 4, 5], date(2026, 7, 15), date(2026, 11, 27))
    assert default.confusion.missed_expired == 9 and default.brier_score > 0.9
    real = backtest([1, 2, 3, 4, 5], date(2026, 7, 15), date(2026, 11, 27),
                    ORSettings(board_sessions=[Session(date=date(2026, 9, 24), capacity=20)]))
    assert real.confusion.warned_expired == 9 and real.brier_score < 0.01
