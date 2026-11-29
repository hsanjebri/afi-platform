"""Plan lookup for a purchase not yet tracked (#161): in-test lines and the synthetic plan, never real titles."""
import math
from decimal import Decimal

import pytest

from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import PlanItem, PlanLineCheck, find_plan_line
from modules.proc_contracts.plan_matching import MIN_SIMILARITY, Line, amount_gap, lookup
from modules.proc_contracts.service import find_plan_line as service_find

SUPPLY = "supplies_services"


def line(n, kind=SUPPLY, cost=150.0, obj=None):
    return Line(n=n, object=obj or f"ligne {n}", kind=kind, zone=None, estimate_kdt=cost)


def scores(table):
    """A scorer reading the similarity of each plan line off a table keyed by the line's label."""
    return lambda _text, obj: table[obj]


def test_empty_plan_is_not_loaded():
    got = lookup([], "acquérir des ordinateurs", "supplies", 150000.0)
    assert (got.status, got.reason, got.plan) == ("plan_not_loaded", "plan_empty", None)
    check = service_find("acquérir des ordinateurs", "supplies", Decimal("150000"), repo=InMemoryRepository([]))
    assert (check.status, check.reason) == ("plan_not_loaded", "plan_empty")


def test_supplies_without_supply_lines_not_found():
    lines = [line(1, "works"), line(2, "study"), line(3, "supervision")]
    for nature in ("supplies", "services"):
        got = lookup(lines, "acquérir des ordinateurs", nature)
        assert (got.status, got.reason) == ("not_found", "no_line_of_this_kind")
    assert lookup(lines, "x", "works", scorer=scores({"ligne 1": 0.9, "ligne 2": 0.0, "ligne 3": 0.0})).status == "found"
    assert lookup(lines, "x", "studies", scorer=scores({"ligne 1": 0.0, "ligne 2": 0.9, "ligne 3": 0.0})).plan == 2


def test_synthetic_plan_has_no_line_for_computers():
    check = find_plan_line("L'AFI souhaite acquérir 50 ordinateurs", "supplies", Decimal("150000"))
    assert isinstance(check, PlanLineCheck) and check.label == "internal"
    assert (check.status, check.reason, check.plan_n) == ("not_found", "below_similarity", None)
    assert 0 <= check.score < MIN_SIMILARITY


@pytest.mark.parametrize("score, status, reason", [
    (MIN_SIMILARITY - 0.001, "not_found", "below_similarity"),
    (MIN_SIMILARITY, "found", "matched"),
    (MIN_SIMILARITY + 0.001, "found", "matched"),
])
def test_similarity_boundary(score, status, reason):
    got = lookup([line(1)], "x", "supplies", scorer=scores({"ligne 1": score}))
    assert (got.status, got.reason) == (status, reason)
    assert got.score == score and (got.plan == 1) is (status == "found")


@pytest.mark.parametrize("second, status", [
    (0.75, "to_decide"),      # a gap of exactly 0.05
    (0.7499, "found"),        # a gap of 0.0501
    (0.80, "to_decide"),      # a tie
])
def test_two_close_lines_to_decide(second, status):
    got = lookup([line(1), line(2)], "x", "supplies", scorer=scores({"ligne 1": 0.80, "ligne 2": second}))
    assert got.status == status and got.plan == 1
    assert got.reason == ("several_close_lines" if status == "to_decide" else "matched")


def test_a_close_line_below_the_minimum_is_not_a_rival():
    got = lookup([line(1), line(2)], "x", "supplies",
                 scorer=scores({"ligne 1": MIN_SIMILARITY + 0.02, "ligne 2": MIN_SIMILARITY - 0.01}))
    assert got.status == "found"


def test_found_returns_plan_n_and_gap():
    lines = [line(7, cost=150.0, obj="a"), line(8, cost=900.0, obj="b")]
    got = lookup(lines, "x", "supplies", 150000.0, scorer=scores({"a": 0.9, "b": 0.5}))
    assert (got.status, got.plan, got.label, got.score) == ("found", 7, "a", 0.9)
    assert got.gap == amount_gap(150000.0, 150.0) == 0.0
    off = lookup(lines, "x", "supplies", 300000.0, scorer=scores({"a": 0.9, "b": 0.5}))
    assert off.gap == pytest.approx(math.log(2))


def test_no_estimate_gives_no_gap_and_ties_prefer_the_closest_estimate_then_the_lowest_number():
    lines = [line(5, cost=500.0, obj="a"), line(6, cost=150.0, obj="b")]
    tie = scores({"a": 0.8, "b": 0.8})
    assert lookup(lines, "x", "supplies", 150000.0, scorer=tie).plan == 6
    got = lookup(lines, "x", "supplies", scorer=tie)
    assert got.plan == 5 and got.gap is None and got.status == "to_decide"


def test_service_reads_the_plan_and_maps_the_result():
    plan = [PlanItem(id="tender-4", n=4, kind="tender", object="Acquisition de matériel informatique 2026",
                     estimated_cost_kdt=150.0),
            PlanItem(id="consultation-1", n=1, kind="consultation", object="Acquisition de matériel informatique 2026")]
    repo = InMemoryRepository([], plan)
    check = service_find("Acquisition de matériel informatique 2026", "supplies", Decimal("150000"), repo=repo)
    assert (check.status, check.reason, check.plan_n, check.score, check.amount_gap) == ("found", "matched", 4, 1.0, 0.0)
    assert check.plan_label == "Acquisition de matériel informatique 2026"
    assert service_find("travaux", "works", None, repo=repo).reason == "no_line_of_this_kind"
