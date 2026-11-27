from datetime import date, timedelta

import pytest

from modules.proc_or.durations import observed_durations, thin_steps
from modules.proc_or.tests.helpers import AS_OF, lot


def test_transitions_ending_after_as_of_are_ignored():
    lots = [lot(1, "evaluated", opening=-60, sent_for_evaluation=-50, evaluation_report=-20),
            lot(2, "evaluated", opening=-70, sent_for_evaluation=-65, evaluation_report=-5)]
    all_, _ = observed_durations(lots)
    assert sorted(all_["evaluation_report"].tolist()) == [30, 60]
    cut, _ = observed_durations(lots, AS_OF - timedelta(days=10))
    assert cut["evaluation_report"].tolist() == [30]           # tender 2's report came later
    assert sorted(cut["sent_for_evaluation"].tolist()) == [5, 10]


def test_thin_steps():
    samples, _ = observed_durations([lot(1, "evaluated", opening=-60, sent_for_evaluation=-50)])
    thin = thin_steps(samples)
    assert "sent_for_evaluation" in thin and "signature_date" in thin


def test_synthetic_no_look_ahead_on_1_june():
    from modules.proc_contracts.contract import list_tenders
    as_of = date(2026, 6, 1)  # day -179 from the reference date 2026-11-27
    lots = list_tenders()
    samples, _ = observed_durations(lots, as_of)
    full, _ = observed_durations(lots)
    for step, arr in samples.items():
        assert len(arr) <= len(full[step])
    # The earliest board in the set is 115's at -160, after -179: no board session had met.
    assert len(samples["board_date"]) == 0
    # Reports on or before -179: only 115's (-205). 112's (-170) and 116's (-175) come later; the full set has 13.
    assert len(samples["evaluation_report"]) == 1
    assert len(full["evaluation_report"]) == 13


def test_synthetic_today_durations_and_thin_steps():
    from modules.proc_contracts.contract import list_tenders
    full, _ = observed_durations(list_tenders())
    # One sample per tender and date pair, negatives excluded.
    # evaluation_report: tenders 104, 105, 106, 107, 109, 110, 111, 112, 113, 114, 115, 117, 118 (108 has no
    # report yet; 116's report precedes its sending, the planted anomaly).
    assert len(full["evaluation_report"]) == 13
    # commission_submission: 105, 106, 109, 110, 112, 113, 114, 115, 116, 117.
    assert len(full["commission_submission"]) == 10
    # board_date (after the commission submission): 106, 110, 112, 115, 116, 117.
    assert len(full["board_date"]) == 6
    # signature_date (after the board): 112, 115, 116.
    assert len(full["signature_date"]) == 3


def test_synthetic_today_results_and_thin_steps_reported():
    from modules.proc_or import service
    from modules.proc_or.contract import ORSettings
    ctx = service.build_context(ORSettings())
    risks = {r.lot_id: r for r in service.open_lot_risks(ORSettings(), ctx)[0]}
    # 111.1: J120 = -160 + 121 = -39, already passed: risk 1.0 observed.
    assert risks["111.1"].risk == 1.0
    # 106: board done at -3 (clamped to 0), J120 = -116 + 121 = +5; signature = 0 + delay, delay uniform on the
    # 13 days 3..15; the simulation counts a signature strictly after J120, i.e. delays 6..15 = 10 of 13.
    assert risks["106"].risk == pytest.approx(10 / 13, abs=0.015)
    # 118: report at -60, J120 = -95 + 121 = +26. Earliest commission +7, the first default board after it is
    # the last board (-2) + 28 = +26, and signing needs at least 3 more days: every path ends after J120.
    assert risks["118"].risk > 0.95
    # Fewer than 5 samples: only the signature step (3 samples).
    assert ctx.run_info().thin_steps == ["signature_date"]
