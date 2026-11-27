"""Remaining-steps simulation shared by Monte Carlo (u ~ U[0,1)) and the projection (u = 0.5).

Days are integers relative to as_of (day 0). Each lot always consumes one uniform per step
and run, so two settings compared with the same seed use common random numbers.
"""
from dataclasses import dataclass, field
from datetime import date

import numpy as np

from modules.proc_contracts.contract import STEPS, TenderLot
from modules.proc_or.contract import ORSettings

N_STEPS = len(STEPS)
SESSION_STEPS = {"commission_submission": "commission", "board_date": "board"}


@dataclass
class Calendars:
    commission: np.ndarray  # sorted day offsets
    board: np.ndarray

    @classmethod
    def from_settings(cls, s: ORSettings, as_of: date) -> "Calendars | None":
        if not s.use_session_calendars:
            return None
        to_days = lambda sessions: np.array(sorted({(x.date - as_of).days for x in sessions or []
                                                    if x.date >= as_of}), dtype=np.int64)
        return cls(to_days(s.commission_sessions), to_days(s.board_sessions))


@dataclass
class LotState:
    k: int            # index of the last step with a date
    last_day: int     # its day offset (may be > 0 for a future opening)
    in_progress: bool  # the next step has started (last_day <= 0)


@dataclass
class SimResult:
    days: dict[str, np.ndarray]       # projected day per remaining step
    flags: set[str] = field(default_factory=set)
    current_step: str | None = None
    elapsed_days: int | None = None


def day_of(d, as_of: date) -> int | None:
    return None if d is None else (d.date() - as_of).days


def lot_state(lot: TenderLot, as_of: date) -> LotState | None:
    known = [j for j, s in enumerate(STEPS) if getattr(lot, s) is not None]
    if not known:
        return None
    k = known[-1]
    last = day_of(getattr(lot, STEPS[k]), as_of)
    return LotState(k=k, last_day=last, in_progress=last <= 0)


def lot_uniforms(lot: TenderLot, seed: int, n_runs: int) -> np.ndarray:
    key = lot.n * 100 + (lot.lot_index or 0)
    return np.random.default_rng([seed, key]).random((N_STEPS, n_runs))


def _pick(sorted_arr: np.ndarray, u: np.ndarray) -> np.ndarray:
    idx = np.minimum((u * len(sorted_arr)).astype(np.int64), len(sorted_arr) - 1)
    return sorted_arr[idx]


def simulate_lot(lot: TenderLot, as_of: date, s: ORSettings, samples: dict[str, np.ndarray],
                 cal: Calendars | None, u: np.ndarray) -> SimResult | None:
    st = lot_state(lot, as_of)
    if st is None:
        return None
    n = u.shape[1]
    cur = np.full(n, st.last_day, dtype=np.int64)
    res = SimResult(days={})
    if st.k + 1 < N_STEPS:
        res.current_step = STEPS[st.k + 1]
        res.elapsed_days = -st.last_day if st.in_progress else 0

    for j in range(st.k + 1, N_STEPS):
        step, uj = STEPS[j], u[j]
        first = j == st.k + 1 and st.in_progress
        arr = samples.get(step, np.array([], dtype=np.int64))

        if step == "signature_date":
            lo, hi = s.signature_delay_days
            cur = np.maximum(cur, 0) + lo + np.minimum((uj * (hi - lo + 1)).astype(np.int64), hi - lo)
        elif step in SESSION_STEPS and cal is not None:
            sessions = getattr(cal, SESSION_STEPS[step])
            lead = s.commission_prep_days if step == "commission_submission" else s.board_lead_days
            ready = np.maximum(cur + lead, 0)
            idx = np.searchsorted(sessions, ready, side="left")
            inside = idx < len(sessions)
            if not inside.all():
                res.flags.add(f"beyond_{SESSION_STEPS[step]}_calendar")
            fallback = ready + (_pick(arr, uj) if len(arr) else 0)
            cur = np.where(inside, sessions[np.minimum(idx, max(len(sessions) - 1, 0))]
                           if len(sessions) else fallback, fallback)
        else:
            if len(arr) == 0:
                res.flags.add(f"no_observed_{step}")
                arr = np.array([0], dtype=np.int64)
            if first:
                elapsed = -st.last_day
                sub = arr[arr >= elapsed]
                if len(sub):
                    d = _pick(sub, uj)
                else:  # longer than every observed case: remaining ~ U[0, median]
                    res.flags.add("beyond_observed_history")
                    med = int(np.median(arr))
                    d = elapsed + np.minimum((uj * (med + 1)).astype(np.int64), med)
            else:
                d = _pick(arr, uj)
            if step == "evaluation_report":
                d = np.rint(d * s.evaluation_factor).astype(np.int64)
                if s.evaluation_max_days is not None:
                    d = np.minimum(d, s.evaluation_max_days)
            cur = cur + d
            if first:
                cur = np.maximum(cur, 0)  # a pending step cannot end before today
        res.days[step] = cur.copy()
    return res
