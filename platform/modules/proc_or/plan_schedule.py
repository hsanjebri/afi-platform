"""Annual plan scheduling under monthly capacity (OR-Tools CP-SAT).

Each plan item goes to one capacity month inside its release window, or stays unscheduled. Two
lexicographic phases, the same shape as `scheduler.py`:
  1) minimise sum(weight x delay months), a heavier item is delayed first only when unavoidable;
  2) with that optimum fixed, minimise the total delay (unweighted).
Months are calendar months (`year * 12 + month - 1`), never positions in the capacity list.
"""
from dataclasses import dataclass, field

from ortools.sat.python import cp_model


def month_index(month: str) -> int:
    """Calendar month number: 2026-12 is 24311, 2027-01 is 24312 (difference 1)."""
    year, number = month.split("-")
    return int(year) * 12 + int(number) - 1


@dataclass
class Candidate:
    item_id: str
    planned: str | None        # "YYYY-MM", None when the plan has no month for this item
    weight: int                # kDT, >= 1
    options: list[int]         # indices in the capacity list, sorted
    delay: dict[int, int] = field(default_factory=dict)   # capacity index -> delay in calendar months


@dataclass
class Slot:
    month: str | None
    delay: int | None
    flags: list[str] = field(default_factory=list)


@dataclass
class Solution:
    status: str
    slots: dict[str, Slot]
    month_used: list[int]


def solve(cands: list[Candidate], capacity: list[tuple[str, int]], max_delay_months: int,
          seed: int = 42, time_limit_s: float = 10.0) -> Solution:
    """`capacity` is [(month, seats)] with distinct months; `cands` carry their eligible indices."""
    if not cands:
        return Solution("OPTIMAL", {}, [0] * len(capacity))
    m = cp_model.CpModel()
    x: dict[tuple[str, int], cp_model.IntVar] = {}
    unsched: dict[str, cp_model.IntVar] = {}
    delay_expr: dict[str, int | object] = {}

    for c in cands:
        u = m.new_bool_var(f"u_{c.item_id}")
        unsched[c.item_id] = u
        for i in c.options:
            x[c.item_id, i] = m.new_bool_var(f"x_{c.item_id}_{i}")
        m.add(sum(x[c.item_id, i] for i in c.options) + u == 1)
        delay_expr[c.item_id] = sum(c.delay[i] * x[c.item_id, i] for i in c.options)

    for i, (_, seats) in enumerate(capacity):
        m.add(sum(v for (item_id, j), v in x.items() if j == i) <= seats)

    # An unscheduled item must cost more than any delay inside the window, otherwise phase 1 would
    # leave it out for free when a seat exists.
    lost = max_delay_months + 1
    weighted = sum(c.weight * (delay_expr[c.item_id] + lost * unsched[c.item_id]) for c in cands)
    total = sum(delay_expr[c.item_id] + lost * unsched[c.item_id] for c in cands)

    solver = cp_model.CpSolver()
    solver.parameters.random_seed = seed
    solver.parameters.num_workers = 1          # deterministic
    solver.parameters.max_time_in_seconds = time_limit_s

    m.minimize(weighted)
    st1 = solver.solve(m)
    if st1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Solution(solver.status_name(st1), {}, [0] * len(capacity))
    m.add(weighted <= round(solver.objective_value))
    for v in list(x.values()) + list(unsched.values()):
        m.add_hint(v, solver.value(v))
    m.minimize(total)
    st2 = solver.solve(m)
    if st2 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Solution(solver.status_name(st2), {}, [0] * len(capacity))
    status = "OPTIMAL" if st1 == st2 == cp_model.OPTIMAL else "FEASIBLE"

    slots: dict[str, Slot] = {}
    for c in cands:
        if solver.value(unsched[c.item_id]):
            slots[c.item_id] = Slot(None, None, ["no_capacity_in_horizon"])
            continue
        i = next(j for j in c.options if solver.value(x[c.item_id, j]))
        flags = ["no_planned_month"] if c.planned is None else []
        slots[c.item_id] = Slot(capacity[i][0], c.delay[i], flags)
    used = [sum(solver.value(v) for (item_id, j), v in x.items() if j == i) for i in range(len(capacity))]
    return Solution(status, slots, used)
