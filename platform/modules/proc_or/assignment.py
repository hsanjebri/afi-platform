"""Workload assignment (OR-Tools CP-SAT): items of work to people under a capacity in days.

Three lexicographic phases, each fixed before the next:
  1) minimise the unassigned effort (serve as much as possible);
  2) minimise the makespan, the heaviest personal load;
  3) minimise sum(load_i x (i + 1)) over the order of the people given: ties go to the first person.
"""
from dataclasses import dataclass

from ortools.sat.python import cp_model


@dataclass
class Solution:
    status: str
    person_of: dict[str, int | None]     # item id -> index of the person, None when unassigned
    loads: list[int]


def solve(efforts: list[tuple[str, int]], capacities: list[int], seed: int = 42,
          time_limit_s: float = 10.0) -> Solution:
    m = cp_model.CpModel()
    x = {(k, p): m.new_bool_var(f"x_{k}_{p}")
         for k, (_, e) in enumerate(efforts) for p, cap in enumerate(capacities) if e <= cap}
    for k in range(len(efforts)):
        m.add(sum(v for (j, _), v in x.items() if j == k) <= 1)
    load = [sum(efforts[k][1] * v for (k, q), v in x.items() if q == p) for p in range(len(capacities))]
    for p, cap in enumerate(capacities):
        m.add(load[p] <= cap)
    total_effort = sum(e for _, e in efforts)
    assigned = sum(efforts[k][1] * v for (k, _), v in x.items())
    makespan = m.new_int_var(0, max(capacities), "makespan")
    for p in range(len(capacities)):
        m.add(makespan >= load[p])
    order_cost = sum((p + 1) * load[p] for p in range(len(capacities)))

    solver = cp_model.CpSolver()
    solver.parameters.random_seed = seed
    solver.parameters.num_workers = 1          # deterministic
    solver.parameters.max_time_in_seconds = time_limit_s

    status = "OPTIMAL"
    for objective, fix in ((total_effort - assigned, lambda v: total_effort - assigned <= v),
                           (makespan, lambda v: makespan <= v), (order_cost, None)):
        m.minimize(objective)
        st = solver.solve(m)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return Solution(solver.status_name(st), {k: None for k, _ in efforts}, [0] * len(capacities))
        if st != cp_model.OPTIMAL:
            status = "FEASIBLE"
        if fix is not None:
            m.add(fix(round(solver.objective_value)))
        m.clear_hints()
        for v in x.values():
            m.add_hint(v, solver.value(v))

    person_of: dict[str, int | None] = {item_id: None for item_id, _ in efforts}
    for (k, p), v in x.items():
        if solver.value(v):
            person_of[efforts[k][0]] = p
    loads = [sum(e for item_id, e in efforts if person_of[item_id] == p) for p in range(len(capacities))]
    return Solution(status, person_of, loads)
