"""Commission / board session scheduler (OR-Tools CP-SAT).

Each candidate lot goes to one commission session (unless already submitted) then one board
session, or stays unscheduled (= expired). Lexicographic objective, both weighted by amount:
  1) minimise sum(weight x expired), 2) with that optimum fixed, minimise sum(weight x waiting days)
where waiting = board session day - earliest board session the lot could reach (ignoring capacity).
"""
from dataclasses import dataclass, field

from ortools.sat.python import cp_model


@dataclass
class Candidate:
    lot_id: str
    needs_commission: bool
    release_day: int          # earliest commission day (or board day if board-only)
    j120_day: int
    weight: int               # kDT, >= 1


@dataclass
class Slot:
    commission_day: int | None
    board_day: int | None
    expired: bool
    waiting: int | None
    flags: list[str] = field(default_factory=list)


@dataclass
class Solution:
    status: str
    slots: dict[str, Slot]
    commission_used: list[int]
    board_used: list[int]


def solve(cands: list[Candidate], commission: list[tuple[int, int]], board: list[tuple[int, int]],
          lead_days: int, signature_delay: int, seed: int = 42, time_limit_s: float = 10.0) -> Solution:
    if not cands:
        return Solution("OPTIMAL", {}, [0] * len(commission), [0] * len(board))
    m = cp_model.CpModel()
    x: dict[tuple[str, int], cp_model.IntVar] = {}
    y: dict[tuple[str, int], cp_model.IntVar] = {}
    unsched, expired_terms, waiting_terms, info = {}, [], [], {}

    for c in cands:
        u = m.new_bool_var(f"u_{c.lot_id}")
        unsched[c.lot_id] = u
        c_opts = [i for i, (d, _) in enumerate(commission) if d >= c.release_day] if c.needs_commission else []
        if c.needs_commission:
            min_board = (commission[c_opts[0]][0] + lead_days) if c_opts else None
        else:
            min_board = c.release_day
        b_opts = [i for i, (d, _) in enumerate(board) if min_board is not None and d >= min_board]
        for i in c_opts:
            x[c.lot_id, i] = m.new_bool_var(f"x_{c.lot_id}_{i}")
        for i in b_opts:
            y[c.lot_id, i] = m.new_bool_var(f"y_{c.lot_id}_{i}")
        if c.needs_commission:
            m.add(sum(x[c.lot_id, i] for i in c_opts) + u == 1)
        if c_opts and b_opts:
            comm_day = sum(commission[i][0] * x[c.lot_id, i] for i in c_opts)
            board_day = sum(board[i][0] * y[c.lot_id, i] for i in b_opts)
            m.add(board_day >= comm_day + lead_days).only_enforce_if(u.Not())
        m.add(sum(y[c.lot_id, i] for i in b_opts) + u == 1)

        earliest = board[b_opts[0]][0] if b_opts else 0
        late = [i for i in b_opts if board[i][0] + signature_delay > c.j120_day]
        expired_terms.append(c.weight * (sum(y[c.lot_id, i] for i in late) + u))
        penalty = (board[-1][0] - earliest + 30) if board else 30
        waiting_terms.append(c.weight * (sum((board[i][0] - earliest) * y[c.lot_id, i] for i in b_opts)
                                         + penalty * u))
        info[c.lot_id] = (c_opts, b_opts, earliest)

    for i, (_, cap) in enumerate(commission):
        m.add(sum(v for (lid, j), v in x.items() if j == i) <= cap)
    for i, (_, cap) in enumerate(board):
        m.add(sum(v for (lid, j), v in y.items() if j == i) <= cap)

    solver = cp_model.CpSolver()
    solver.parameters.random_seed = seed
    solver.parameters.num_workers = 1          # deterministic
    solver.parameters.max_time_in_seconds = time_limit_s

    expired_obj = sum(expired_terms)
    m.minimize(expired_obj)
    st1 = solver.solve(m)
    if st1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Solution(solver.status_name(st1), {}, [0] * len(commission), [0] * len(board))
    m.add(expired_obj <= round(solver.objective_value))
    for v in list(x.values()) + list(y.values()) + list(unsched.values()):
        m.add_hint(v, solver.value(v))
    m.minimize(sum(waiting_terms))
    st2 = solver.solve(m)
    if st2 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):  # keep phase-1 status name for clarity
        return Solution(solver.status_name(st2), {}, [0] * len(commission), [0] * len(board))
    status = "OPTIMAL" if st1 == st2 == cp_model.OPTIMAL else "FEASIBLE"

    slots: dict[str, Slot] = {}
    for c in cands:
        c_opts, b_opts, earliest = info[c.lot_id]
        if solver.value(unsched[c.lot_id]):
            flags = [] if b_opts else ["no_session_in_horizon"]
            slots[c.lot_id] = Slot(None, None, True, None, flags)
            continue
        cd = next((commission[i][0] for i in c_opts if solver.value(x[c.lot_id, i])), None)
        bd = next(board[i][0] for i in b_opts if solver.value(y[c.lot_id, i]))
        slots[c.lot_id] = Slot(cd, bd, bd + signature_delay > c.j120_day, bd - earliest)
    used_c = [sum(solver.value(v) for (lid, j), v in x.items() if j == i) for i in range(len(commission))]
    used_b = [sum(solver.value(v) for (lid, j), v in y.items() if j == i) for i in range(len(board))]
    return Solution(status, slots, used_c, used_b)


def first_come(cands: list[Candidate], commission: list[tuple[int, int]], board: list[tuple[int, int]],
               lead_days: int, signature_delay: int) -> Solution:
    """Current practice (#75): first come, first served. Lots are taken in the order they become ready
    (release day, then lot id); each goes to the first commission session with room, then the first board
    session with room at least `lead_days` later. Nothing is held back, so a lot that will be late still uses
    a seat. Same calendars, capacities and waiting measure as `solve`, for a like-for-like comparison."""
    used_c, used_b = [0] * len(commission), [0] * len(board)
    slots: dict[str, Slot] = {}
    for c in sorted(cands, key=lambda c: (c.release_day, c.lot_id)):
        c_opts = [i for i, (d, _) in enumerate(commission) if d >= c.release_day] if c.needs_commission else []
        min_board = ((commission[c_opts[0]][0] + lead_days) if c_opts else None) if c.needs_commission \
            else c.release_day
        b_opts = [i for i, (d, _) in enumerate(board) if min_board is not None and d >= min_board]
        earliest = board[b_opts[0]][0] if b_opts else 0

        ci = next((i for i in c_opts if used_c[i] < commission[i][1]), None) if c.needs_commission else None
        if c.needs_commission and ci is None:
            slots[c.lot_id] = Slot(None, None, True, None, ["no_session_in_horizon"])
            continue
        start = commission[ci][0] + lead_days if ci is not None else c.release_day
        bi = next((i for i, (d, cap) in enumerate(board) if d >= start and used_b[i] < cap), None)
        if bi is None:
            slots[c.lot_id] = Slot(None, None, True, None, ["no_session_in_horizon"])
            continue
        if ci is not None:
            used_c[ci] += 1
        used_b[bi] += 1
        bd = board[bi][0]
        slots[c.lot_id] = Slot(commission[ci][0] if ci is not None else None, bd,
                               bd + signature_delay > c.j120_day, bd - earliest)
    return Solution("FIRST_COME", slots, used_c, used_b)
