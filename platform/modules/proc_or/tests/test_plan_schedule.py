from datetime import date

import pytest
from pydantic import ValidationError

from modules.proc_contracts.contract import PlanItem
from modules.proc_or.contract import MonthCapacity, PlanScheduleRequest, plan_schedule

AS_OF = date(2026, 11, 29)


def item(n: int, planned: str | None, cost: float | None = 1000.0) -> PlanItem:
    return PlanItem(id=f"tender-{n}", n=n, kind="tender", object=f"o{n}", estimated_cost_kdt=cost,
                    planned={"publish": planned})


def run(items, caps: dict[str, int], max_delay: int = 6, **kw):
    req = PlanScheduleRequest(as_of=AS_OF, capacity=[MonthCapacity(month=m, seats=s) for m, s in caps.items()],
                              max_delay_months=max_delay, **kw)
    return plan_schedule(req, items)


def by_id(res):
    return {s.item_id: s for s in res.slots}


def test_capacity_respected_per_month():
    res = run([item(1, "2026-12"), item(2, "2026-12"), item(3, "2026-12")], {"2026-12": 2, "2027-01": 2})
    assert all(m.used <= m.capacity for m in res.month_load)
    assert sum(m.used for m in res.month_load) == 3
    assert [m.used for m in res.month_load] == [2, 1]


def test_release_month_respected():
    res = run([item(1, "2027-01"), item(2, "2027-02")], {"2026-12": 5, "2027-01": 5, "2027-02": 5})
    for s in res.slots:
        assert s.scheduled_month >= s.planned_month


def test_capacity_exactly_equal_to_demand():
    res = run([item(1, "2026-12"), item(2, "2026-12")], {"2026-12": 2})
    assert [s.delay_months for s in res.slots] == [0, 0]
    assert res.delayed_count == 0 and res.total_delay_months == 0


def test_zero_capacity_month():
    res = run([item(1, "2026-12")], {"2026-12": 0, "2027-01": 1})
    s = res.slots[0]
    assert s.scheduled_month == "2027-01" and s.delay_months == 1
    assert [m.used for m in res.month_load] == [0, 1]


def test_zero_delay_window_leaves_item_unscheduled():
    res = run([item(1, "2026-12"), item(2, "2026-12")], {"2026-12": 1, "2027-01": 5}, max_delay=0)
    assert len(res.unscheduled) == 1
    lost = by_id(res)[res.unscheduled[0]]
    assert lost.scheduled_month is None and "no_capacity_in_horizon" in lost.flags
    assert any(r.code == "no_capacity_in_horizon" and r.item_id == lost.item_id for r in res.explanation)


def test_delay_window_counts_calendar_months_not_entries():
    # the only seat is 3 calendar months later, window is 2
    res = run([item(1, "2026-12")], {"2026-12": 0, "2027-03": 5}, max_delay=2)
    assert res.unscheduled == ["tender-1"]
    res = run([item(1, "2026-12")], {"2026-12": 0, "2027-03": 5}, max_delay=3)
    assert res.slots[0].delay_months == 3


def test_year_boundary_delay():
    res = run([item(1, "2026-12")], {"2027-01": 1})
    assert res.slots[0].delay_months == 1


def test_missing_planned_month_flagged():
    res = run([item(1, None)], {"2026-12": 1})
    s = res.slots[0]
    assert "no_planned_month" in s.flags and s.delay_months == 0 and s.scheduled_month == "2026-12"


def test_heavier_item_keeps_its_month():
    res = run([item(1, "2026-12", cost=100), item(2, "2026-12", cost=9000)], {"2026-12": 1, "2027-01": 1})
    s = by_id(res)
    assert s["tender-2"].delay_months == 0 and s["tender-1"].delay_months == 1


def test_unscheduled_items_listed():
    res = run([item(1, "2026-12"), item(2, "2026-12"), item(3, "2026-12")], {"2026-12": 1}, max_delay=0)
    assert len(res.unscheduled) == 2
    assert {s.item_id for s in res.slots if s.scheduled_month is None} == set(res.unscheduled)
    assert len(res.slots) == 3


def test_item_ids_filter():
    res = run([item(1, "2026-12"), item(2, "2026-12")], {"2026-12": 5}, item_ids=["tender-2"])
    assert [s.item_id for s in res.slots] == ["tender-2"]


def test_deterministic_with_seed():
    items = [item(n, "2026-12", cost=100.0 * n) for n in range(1, 7)]
    a = run(items, {"2026-12": 2, "2027-01": 2, "2027-02": 2})
    b = run(items, {"2026-12": 2, "2027-01": 2, "2027-02": 2})
    assert a.model_dump_json() == b.model_dump_json()


def test_explanation_and_decision_marker():
    res = run([item(1, "2026-12"), item(2, "2026-12")], {"2026-12": 1, "2027-01": 1})
    assert res.label == "simulé" and res.requires_human_decision is True
    assert res.explanation and res.proposal_rule and res.assumptions
    delayed = [s for s in res.slots if s.delay_months]
    assert len(delayed) == 1
    assert any(r.item_id == delayed[0].item_id and r.code == "delayed_by_capacity" for r in res.explanation)


def test_duplicate_capacity_month_rejected():
    with pytest.raises(ValidationError):
        PlanScheduleRequest(as_of=AS_OF, capacity=[MonthCapacity(month="2026-12", seats=1),
                                                   MonthCapacity(month="2026-12", seats=1)])


def test_capacity_validation():
    with pytest.raises(ValidationError):
        MonthCapacity(month="2026-13", seats=1)
    with pytest.raises(ValidationError):
        MonthCapacity(month="2026-12", seats=-1)
    with pytest.raises(ValidationError):
        PlanScheduleRequest(as_of=AS_OF, capacity=[])
