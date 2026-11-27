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


@pytest.mark.afi_data
def test_real_data_no_look_ahead_on_15_july():
    from modules.proc_contracts.contract import list_tenders
    as_of = date(2026, 7, 15)
    lots = list_tenders()
    samples, _ = observed_durations(lots, as_of)
    full, _ = observed_durations(lots)
    for step, arr in samples.items():
        assert len(arr) <= len(full[step])
    assert len(samples["board_date"]) == 0  # no board session had met by 15 July
    assert len(samples["evaluation_report"]) < len(full["evaluation_report"])


@pytest.mark.afi_data
def test_real_data_today_results_unchanged_and_thin_steps_reported():
    from modules.proc_or import service
    from modules.proc_or.contract import ORSettings
    ctx = service.build_context(ORSettings())
    risks = {r.lot_id: r for r in service.open_lot_risks(ORSettings(), ctx)[0]}
    assert risks["10"].risk == pytest.approx(9 / 13, abs=0.015) and risks["11.1"].risk == 1.0
    assert risks["12"].risk > 0.95
    assert ctx.run_info().thin_steps == ["signature_date"]
