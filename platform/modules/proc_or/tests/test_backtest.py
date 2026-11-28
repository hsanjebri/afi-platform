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


# ---- synthetic portfolio: tenders 101-118 replayed on 2026-10-01 (offset -57), truth 2026-11-27 -----------
SYN_NS = list(range(101, 119))
SYN_AS_OF = date(2026, 10, 1)


def test_synthetic_backtest_rows_and_outcomes():
    from modules.proc_or.contract import backtest
    res = backtest(SYN_NS, SYN_AS_OF, date(2026, 11, 27))
    # Known on 2026-10-01 (-57): a lot is launched when tuneps (opening - 20) <= -57, i.e. opening <= -37, which
    # drops 101, 102, 103 (not launched). Status from the dated steps known by then:
    #   104 sent at -50 (unknown) -> opened; 105/107/118/117 report known, submission not -> evaluated;
    #   111.2 report -100 known -> evaluated; 106/109/110 submission (-60/-70/-60) known, board not -> at_commission;
    #   108, 111.1, 114 sent known, report not -> under_evaluation.
    # Closed by then: 112, 115, 116 (signed at -110/-150/-120) and 113 (submission -100 -> unsuccessful).
    assert sorted(r.lot_id for r in res.rows) == sorted(
        ["104.1", "104.2", "104.3", "105", "106", "107", "108", "109", "110", "111.1", "111.2", "114", "117", "118"])
    assert len(res.rows) == 14
    assert sorted(res.not_open) == ["101", "102", "103", "112", "113", "115", "116"]
    status = {r.lot_id: r.status_at_as_of for r in res.rows}
    assert {s for lid, s in status.items() if lid.startswith("104.")} == {"opened"}
    assert {r.status_at_as_of for r in res.rows if r.n == 104} == {"opened"}
    assert {k for k, v in status.items() if v == "evaluated"} == {"105", "107", "111.2", "117", "118"}
    assert {k for k, v in status.items() if v == "at_commission"} == {"106", "109", "110"}
    assert {k for k, v in status.items() if v == "under_evaluation"} == {"108", "111.1", "114"}
    # Outcome on the truth day (offset 0): J120 = opening + 121 is -3 (108), -5 (109), -6 (110), -39 (111.x):
    # unsigned and before the truth date -> expired. Others (107 has J120 on the truth date itself: 0 is
    # not < 0) stay open. No lot was decided unsuccessful among the open ones.
    outcomes = {r.lot_id: r.outcome for r in res.rows}
    assert sorted(k for k, v in outcomes.items() if v == "expired") == ["108", "109", "110", "111.1", "111.2"]
    assert all(v == "open" for k, v in outcomes.items() if v != "expired")
    assert "unsuccessful" not in outcomes.values()
    # Boards held by 2026-10-01: 112 (-130), 115 (-160), 116 (-130) -> 3 samples (< 5): thin.
    assert res.run.observed_samples["board_date"] == 3
    assert "board_date" in res.run.thin_steps and res.label == "simulé"
    assert backtest(SYN_NS, SYN_AS_OF, date(2026, 11, 27)) == res   # deterministic


def test_synthetic_calendar_assumption_decides_the_backtest():
    """The default calendar lets some simulated paths sign in time; a board calendar with nothing before 2027
    makes every expiry certain."""
    from modules.proc_or.contract import backtest
    default = backtest(SYN_NS, SYN_AS_OF, date(2026, 11, 27))
    # Default calendar: boards anchored on the last board held by 2026-10-01 (07-20), every 28 days: sessions on
    # 10-12 and 11-09 fall before the J120 of 108/109/110 (11-24, 11-22, 11-21), so some paths sign in time.
    # Only the relation is asserted.
    assert default.brier_score > 0.0 and default.confusion.warned_expired < 5
    # Only board session on 2027-01-15: no board can sit before any scored lot's J120, so the five expired
    # lots have risk 1.0 (the scored rows are the 5 expired ones; the open rows are not scored).
    late = backtest(SYN_NS, SYN_AS_OF, date(2026, 11, 27),
                    ORSettings(board_sessions=[Session(date=date(2027, 1, 15), capacity=20)]))
    assert late.confusion.warned_expired == 5 and late.confusion.missed_expired == 0
    assert late.brier_score == 0.0


# ---- lots without J120 ---------------------------------------------------------------------------------------
def test_outcome_unknown_without_j120():
    open_no_j120 = lot(1, "opened", tuneps_insertion=-200, opening=-150).model_copy(update={"j120": None})
    outcome, basis = bt.outcome_of(open_no_j120, AS_OF)
    assert outcome == "unknown" and "J120 manquant" in basis and "ouverture" not in basis
    unsuccessful = lot(2, "unsuccessful", tuneps_insertion=-200, opening=-150).model_copy(update={"j120": None})
    assert bt.outcome_of(unsuccessful, AS_OF)[0] == "unsuccessful"


def test_backtest_with_a_lot_without_j120():
    """A lot still open after snapshot reconstruction, with an opening date and no J120."""
    undated = lot(3, "opened", tuneps_insertion=-200, opening=-150).model_copy(update={"j120": None})
    lots = [approved(1, j120=100, signed=-5), approved(2, j120=-29), undated]
    res = bt.backtest([1, 2, 3], AS_OF_PAST, AS_OF, EMPIRICAL, lots=lots)
    row = next(r for r in res.rows if r.lot_id == "3")
    assert row.predicted_risk is None and row.outcome == "unknown" and "missing_j120" in row.flags
    c = res.confusion
    scored = [r for r in res.rows if r.outcome in ("on_time", "expired")]
    assert len(scored) == 2 and c.warned_expired + c.warned_on_time + c.missed_expired + c.quiet_on_time == 2


def test_backtest_with_the_issue_shapes_does_not_raise():
    """Published without opening (no J120) and an open lot with no step date at all: both are not launched
    in the snapshot, so they never reach the outcome guard."""
    published = lot(4, "published", tuneps_insertion=-200)
    no_dates = lot(5, "opened")
    lots = [approved(1, j120=100, signed=-5), published, no_dates]
    res = bt.backtest([1, 4, 5], AS_OF_PAST, AS_OF, EMPIRICAL, lots=lots)
    assert {r.lot_id for r in res.rows} | set(res.not_open) == {"1", "4", "5"}
