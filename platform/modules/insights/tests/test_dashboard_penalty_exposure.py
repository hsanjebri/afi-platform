"""Penalty exposure: the 5 % cap is marked per contract and copied from proc_execution, never recomputed here."""
from datetime import date, timedelta
from decimal import Decimal

from modules.insights.dashboard_phase2 import penalties_from
from modules.insights.tests.dashboard_helpers import AS_OF, exposure_of, execution_contract, penalty_line

DUE = date(2026, 10, 1)


def late_by(days: int, amount="1000000", ref="S-01"):
    """Amount 1 000 000 at 1/1000: 1 000 a day, cap 50 000, reached on day 50."""
    return penalty_line(execution_contract(ref, amount, due=DUE, delivered=DUE + timedelta(days=days)))


def bar_for(days: int):
    line = late_by(days)
    return penalties_from([line], exposure_of([line])).bars[0]


def test_day_49_below_cap():
    bar = bar_for(49)
    assert (bar.days_late, bar.penalty, bar.uncapped, bar.cap, bar.capped) == (
        49, Decimal("49000"), Decimal("49000"), Decimal("50000"), False)


def test_day_50_reaches_cap_exactly():
    bar = bar_for(50)
    # proc_rules caps only when the raw amount is strictly above the cap: at the cap it is not yet "capped"
    assert (bar.penalty, bar.uncapped, bar.cap, bar.capped) == (
        Decimal("50000"), Decimal("50000"), Decimal("50000"), False)


def test_day_51_is_capped():
    bar = bar_for(51)
    assert (bar.penalty, bar.uncapped, bar.cap, bar.capped) == (
        Decimal("50000"), Decimal("51000"), Decimal("50000"), True)


def test_on_time_contract_has_zero_bar():
    bar = bar_for(0)
    assert (bar.days_late, bar.penalty, bar.uncapped, bar.capped, bar.state) == (0, Decimal("0"), Decimal("0"), False, "on_time")
    assert bar.cap == Decimal("50000")


def test_total_and_capped_count_equal_exposure():
    lines = [late_by(51, ref="A"), late_by(10, ref="B"), late_by(0, ref="C")]
    exposure = exposure_of(lines)
    chart = penalties_from(lines, exposure)
    assert chart.total == exposure.total == Decimal("60000")
    assert chart.capped_contracts == exposure.capped_contracts == 1
    assert chart.as_of == AS_OF
    assert (chart.heading.key, chart.heading.params) == ("penalties.capped", {"capped": 1, "contracts": 3})


def test_cap_is_per_contract_not_on_total():
    lines = [late_by(60, "1000000", "A"), late_by(60, "200000", "B")]
    chart = penalties_from(lines, exposure_of(lines))
    assert [bar.cap for bar in chart.bars] == [Decimal("50000"), Decimal("10000")]
    assert chart.total == Decimal("60000")
    assert chart.total not in [bar.cap for bar in chart.bars]      # no mark sits on the total


def test_assumed_final_amount_flag_passed_through():
    assert "final_amount_assumed_equal_to_amount" in bar_for(5).flags


def test_bars_keep_penalty_lines_order():
    lines = [late_by(51, ref="Z"), late_by(10, ref="A"), late_by(0, ref="M")]
    chart = penalties_from(lines, exposure_of(lines))
    assert [bar.ref for bar in chart.bars] == ["Z", "A", "M"]


def test_uncapped_and_empty_headings():
    lines = [late_by(10)]
    chart = penalties_from(lines, exposure_of(lines))
    assert (chart.heading.key, chart.heading.params) == ("penalties.uncapped", {"contracts": 1})
    empty = penalties_from([], exposure_of([]))
    assert empty.heading.key == "penalties.empty" and empty.bars == []
    assert (chart.basis, chart.label, chart.filters_apply) == ("sample", "simulé", False)


def test_share_is_penalty_over_contract_value():
    line = late_by(7, amount="300000")           # 300 a day: 2 100 over 300 000 = 0.70 %
    bar = penalties_from([line], exposure_of([line])).bars[0]
    assert bar.penalty == Decimal("2100")
    assert bar.penalty_pct == (line.penalty * 100 / line.contract.amount_excl_vat).quantize(Decimal("0.01"))
    assert bar.penalty_pct == Decimal("0.70")
    odd = late_by(1, amount="3000000")           # 3 000 / 3 000 000 -> 0.10 ; rounding half up below
    assert penalties_from([odd], exposure_of([odd])).bars[0].penalty_pct == Decimal("0.10")
    rounded = late_by(1, amount="1600").model_copy(update={"penalty": Decimal("1"), "uncapped": Decimal("1")})
    assert penalties_from([rounded], exposure_of([rounded])).bars[0].penalty_pct == Decimal("0.06")  # 0.0625 -> 0.06
    half = late_by(1, amount="800").model_copy(update={"penalty": Decimal("1")})
    assert penalties_from([half], exposure_of([half])).bars[0].penalty_pct == Decimal("0.13")        # 0.125 -> 0.13


def test_cap_share_comes_from_proc_rules_not_a_constant():
    line = late_by(10).model_copy(update={"cap": Decimal("123456")})
    bar = penalties_from([line], exposure_of([line])).bars[0]
    assert bar.cap_pct == Decimal("12.35")       # 123 456 / 1 000 000, not a fixed 5


def test_capped_flag_is_copied_not_derived_from_shares():
    base = late_by(10, amount="1000000")
    line = base.model_copy(update={"penalty": Decimal("49999.999"), "uncapped": Decimal("49999.999"),
                                   "cap": Decimal("50000"), "capped": False})
    bar = penalties_from([line], exposure_of([line])).bars[0]
    assert bar.penalty_pct == bar.cap_pct == Decimal("5.00")
    assert bar.capped is False
    flagged = line.model_copy(update={"capped": True})
    assert penalties_from([flagged], exposure_of([flagged])).bars[0].capped is True


def test_cap_boundary_days_49_50_51_shares():
    below, at_cap, above = bar_for(49), bar_for(50), bar_for(51)
    assert (below.penalty_pct, below.cap_pct) == (Decimal("4.90"), Decimal("5.00"))
    assert at_cap.penalty_pct == at_cap.cap_pct == Decimal("5.00")
    assert above.penalty_pct == above.cap_pct == Decimal("5.00")
    assert above.uncapped_pct == Decimal("5.10")


def test_zero_value_contract_is_not_computable_no_division():
    zero = late_by(5, amount="0", ref="Z")
    ok = late_by(5, ref="A")
    chart = penalties_from([zero, ok], exposure_of([zero, ok]))
    assert [bar.ref for bar in chart.bars] == ["A"]
    assert chart.not_computable == 1 and chart.contracts == 2
    only = penalties_from([zero], exposure_of([zero]))
    assert only.bars == [] and only.not_computable == only.contracts == 1


def test_late_count_excludes_on_time_contracts():
    lines = [late_by(10, ref="A"), late_by(0, ref="B"), penalty_line(execution_contract("C", due=DUE + timedelta(days=400)))]
    chart = penalties_from(lines, exposure_of(lines))
    assert (chart.late_contracts, chart.contracts, chart.not_computable) == (1, 3, 0)
    calm = [late_by(0, ref="A"), late_by(0, ref="B")]
    assert penalties_from(calm, exposure_of(calm)).late_contracts == 0
