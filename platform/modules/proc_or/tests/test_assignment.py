import pytest
from pydantic import ValidationError

from modules.proc_or.contract import assign_work
from modules.proc_or.tests.workload_helpers import item, person, request


def owner(res):
    return {a.item_id: a.person_id for a in res.assignments}


def load(res, person_id):
    return next(x for x in res.loads if x.person_id == person_id)


def test_balances_workload():
    res = assign_work(request([item(f"w{i}", 3) for i in range(4)], [person("a", 6), person("b", 6)]))
    assert [x.load_days for x in res.loads] == [6, 6]
    assert res.makespan_days == 6 and res.unassigned == []


def test_tie_breaks_to_first_person():
    res = assign_work(request([item("w", 2)], [person("a", 10), person("b", 10)]))
    assert owner(res) == {"w": "a"}


def test_exact_capacity_boundary():
    res = assign_work(request([item("w1", 2), item("w2", 3)], [person("a", 5)]))
    assert load(res, "a").load_days == 5 and load(res, "a").utilisation == 1.0
    assert res.unassigned == []


def test_zero_capacity_person_unused():
    res = assign_work(request([item("w1", 2), item("w2", 2)], [person("z", 0), person("a", 10)]))
    assert load(res, "z").load_days == 0 and load(res, "z").utilisation == 0.0
    assert set(owner(res).values()) == {"a"}


def test_single_person_gets_everything():
    res = assign_work(request([item(f"w{i}", 2) for i in range(3)], [person("a", 10)]))
    assert set(owner(res).values()) == {"a"} and load(res, "a").load_days == 6


def test_item_exceeding_every_capacity_flagged():
    res = assign_work(request([item("big", 10)], [person("a", 4), person("b", 5)]))
    assert res.unassigned == ["big"] and res.assignments[0].flags == ["exceeds_every_capacity"]
    assert res.makespan_days is None


def test_unassigned_when_capacity_short():
    res = assign_work(request([item(f"w{i}", 4) for i in range(3)], [person("a", 8)]))
    assert len(res.unassigned) == 1 and load(res, "a").load_days == 8
    assert sum(i.effort_days for i in res.assignments if i.person_id is None) == 4


def test_serves_more_effort_over_fewer_items():
    # 3 + 3 = 6 j served beats 5 j alone, even though it is two items instead of one
    res = assign_work(request([item("a5", 5), item("b3", 3), item("c3", 3)], [person("p", 6)]))
    assert load(res, "p").load_days == 6 and res.unassigned == ["a5"]


def test_explanation_and_decision_marker():
    res = assign_work(request([item("w1", 2), item("big", 99)], [person("a", 5)]))
    assert res.label == "simulé" and res.requires_human_decision is True
    assert {r.item_id for r in res.explanation} == {"w1", "big"}
    assert any("aucune donnée de personnel" in a for a in res.assumptions)


def test_deterministic():
    r = request([item(f"w{i}", 1 + i % 3) for i in range(8)], [person("a", 9), person("b", 9), person("c", 9)])
    assert assign_work(r).model_dump_json() == assign_work(r).model_dump_json()


def test_validation():
    with pytest.raises(ValidationError):
        request([item("w", 1)], [])
    with pytest.raises(ValidationError):
        item("w", 0)
    with pytest.raises(ValidationError):
        person("a", -1)
    with pytest.raises(ValidationError):
        request([item("w", 1), item("w", 2)], [person("a", 5)])


def test_one_day_over_capacity_is_refused():
    res = assign_work(request([item("w1", 5), item("w2", 4)], [person("a", 8)]))
    assert load(res, "a").load_days == 5 and res.unassigned == ["w2"]
