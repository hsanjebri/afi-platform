"""The blocking-step rule of proc_or, on invented objects."""
from modules.proc_or.contract import CriticalPathResult, LotRisk, LotRiskStep, blocking_step, blocking_step_of


def risk_with(step):
    return LotRisk(lot_id="1", n=1, lot=None, status="opened", j120=None, days_left=None, risk=0.5,
                   simulated=True, current_step=step, elapsed_days=None)


def path_with(remaining):
    return CriticalPathResult(lot_id="1", n=1, status="opened", critical_path=[], steps=[],
                              projected_signature=None, j120=None, slack_days=None, bottleneck_step=None,
                              remaining_bottleneck_step=remaining)


def test_remaining_bottleneck_wins_over_current_step():
    assert blocking_step(risk_with("evaluation_report"), path_with("board_date")) == "board_date"


def test_no_path_falls_back_to_current_step():
    assert blocking_step(risk_with("opening"), None) == "opening"


def test_path_without_remaining_bottleneck_falls_back_to_current_step():
    assert blocking_step(risk_with("opening"), path_with(None)) == "opening"
    assert blocking_step(risk_with("opening"), path_with("")) == "opening"


def test_no_step_at_all_is_none():
    assert blocking_step(risk_with(None), None) is None
    assert blocking_step(risk_with(""), None) is None
    assert blocking_step(risk_with(None), path_with(None)) is None


def test_failed_path_gives_no_step_even_with_a_current_step():
    entry = LotRiskStep(lot_id="1", risk=risk_with("opening"), critical_path=None, path_error="ValueError")
    assert blocking_step_of(entry) is None


def test_entry_without_error_equals_the_rule():
    for path in (None, path_with("board_date"), path_with(None)):
        entry = LotRiskStep(lot_id="1", risk=risk_with("opening"), critical_path=path)
        assert blocking_step_of(entry) == blocking_step(entry.risk, path)
