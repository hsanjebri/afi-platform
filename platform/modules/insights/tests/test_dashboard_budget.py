"""Committed versus paid on the sample contracts: month buckets, the as_of boundary, undated contracts."""
from datetime import date
from decimal import Decimal

from modules.insights.dashboard_phase2 import budget_from
from modules.insights.tests.dashboard_helpers import execution_contract

AS_OF = date(2026, 11, 15)


def one(start, payments=(), amount="100000", ref="S-01"):
    return execution_contract(ref, amount, start=start, payments=payments)


def last(series):
    return series.points[-1]


def test_payment_on_as_of_counts():
    series = budget_from([one(date(2026, 11, 1), [(AS_OF, "40000")])], AS_OF)
    assert series.paid_total == Decimal("40000") and last(series).paid_cum == Decimal("40000")


def test_payment_day_after_as_of_not_counted():
    series = budget_from([one(date(2026, 11, 1), [(date(2026, 11, 16), "40000")])], AS_OF)
    assert series.paid_total == Decimal("0") and last(series).paid_cum == Decimal("0")


def test_payments_on_month_end_and_next_month_start_split_buckets():
    series = budget_from([one(date(2026, 10, 1), [(date(2026, 10, 31), "10000"), (date(2026, 11, 1), "20000")])],
                         AS_OF)
    assert [(p.month, p.paid_cum) for p in series.points] == [
        ("2026-10", Decimal("10000")), ("2026-11", Decimal("30000"))]


def test_contract_without_payments_is_committed_only():
    series = budget_from([one(date(2026, 11, 1))], AS_OF)
    assert (series.committed_total, series.paid_total) == (Decimal("100000"), Decimal("0"))
    assert (last(series).committed_cum, last(series).paid_cum) == (Decimal("100000"), Decimal("0"))


def test_start_after_as_of_not_committed():
    series = budget_from([one(date(2026, 11, 16)), one(date(2026, 11, 15), ref="S-02", amount="5000")], AS_OF)
    assert series.committed_total == Decimal("5000")      # start == as_of counts, as_of + 1 does not
    assert series.undated == 0


def test_undated_contract_counted_not_plotted():
    series = budget_from([one(None, [(date(2026, 11, 2), "1000")]), one(date(2026, 11, 1), ref="S-02")], AS_OF)
    assert series.undated == 1
    assert series.committed_total == Decimal("100000")    # the undated one is not on the curve
    assert series.paid_total == Decimal("1000")           # ...but a payment it received is real


def test_months_without_events_repeat_cumulative():
    series = budget_from([one(date(2026, 8, 5), [(date(2026, 11, 3), "7000")])], AS_OF)
    assert [p.month for p in series.points] == ["2026-08", "2026-09", "2026-10", "2026-11"]
    assert [p.committed_cum for p in series.points] == [Decimal("100000")] * 4
    assert [p.paid_cum for p in series.points] == [Decimal("0"), Decimal("0"), Decimal("0"), Decimal("7000")]


def test_months_cross_a_year_end():
    series = budget_from([one(date(2025, 11, 20))], date(2026, 2, 1))
    assert [p.month for p in series.points] == ["2025-11", "2025-12", "2026-01", "2026-02"]


def test_last_point_equals_totals():
    contracts = [one(date(2026, 9, 1), [(date(2026, 10, 1), "30000")]),
                 one(date(2026, 10, 10), [(date(2026, 11, 10), "5000")], amount="80000", ref="S-02")]
    series = budget_from(contracts, AS_OF)
    assert (last(series).committed_cum, last(series).paid_cum) == (series.committed_total, series.paid_total)
    assert (series.committed_total, series.paid_total) == (Decimal("180000"), Decimal("35000"))


def test_paid_pct_rounds_down():
    series = budget_from([one(date(2026, 11, 1), [(date(2026, 11, 2), "174000")], amount="180000")], AS_OF)
    assert (series.heading.key, series.heading.params) == ("budget.progress", {"paid_pct": 96})


def test_no_contract_gives_empty_heading():
    series = budget_from([], AS_OF)
    assert (series.points, series.heading.key) == ([], "budget.empty")
    assert series.committed_total == Decimal("0")
    assert (series.basis, series.label, series.filters_apply) == ("sample", "simulé", False)


def test_only_undated_contracts_give_empty_heading():
    series = budget_from([one(None)], AS_OF)
    assert series.points == [] and series.heading.key == "budget.empty" and series.undated == 1
