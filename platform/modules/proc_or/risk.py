"""Critical path (CPM over the step graph) and Monte Carlo offer-expiry risk per lot."""
from datetime import date, timedelta

import networkx as nx
import numpy as np

from modules.proc_contracts.contract import STEPS, TenderLot
from modules.proc_or.contract import OPEN_STATUSES, CriticalPathResult, LotRisk, ORSettings, StepPoint
from modules.proc_or.display import result_label
from modules.proc_or.simulate import N_STEPS, Calendars, day_of, lot_state, lot_uniforms, simulate_lot


def _to_date(as_of: date, day: int | None) -> date | None:
    return None if day is None else as_of + timedelta(days=int(day))


def critical_path(lot: TenderLot, as_of: date, s: ORSettings, samples: dict[str, np.ndarray],
                  cal: Calendars | None) -> CriticalPathResult | None:
    """Median projection of the remaining steps (u = 0.5), then a CPM forward/backward pass
    against J120. The AFI process is a chain, so every step is on the critical path; the value
    is the projected signature, the slack and the latest date for each remaining step."""
    st = lot_state(lot, as_of)
    if st is None:
        return None
    sim = simulate_lot(lot, as_of, s, samples, cal, np.full((N_STEPS, 1), 0.5))
    days: dict[str, tuple[int, str]] = {}
    for j, step in enumerate(STEPS):
        actual = day_of(getattr(lot, step), as_of)
        if actual is not None:
            days[step] = (actual, "actual")
        elif j > st.k:
            days[step] = (int(sim.days[step][0]), "projected")

    g = nx.DiGraph()
    present = [s_ for s_ in STEPS if s_ in days]
    for a, b in zip(present, present[1:]):
        g.add_edge(a, b, weight=days[b][0] - days[a][0])
    if len(present) == 1:
        g.add_node(present[0])

    j120 = day_of(lot.j120, as_of)
    latest: dict[str, int] = {}
    if j120 is not None:
        for node in reversed(list(nx.topological_sort(g))):
            succ = list(g.successors(node))
            latest[node] = j120 if not succ else min(
                latest[x] - max(g[node][x]["weight"], 0) for x in succ)
    # latest date / slack only matter for steps still to come
    slack = {k: latest[k] - days[k][0] for k in latest if days[k][1] == "projected"}
    critical = list(nx.topological_sort(g))  # chain graph: the whole chain is critical

    points = []
    prev = None
    for step in STEPS:
        if step in days:
            d, src = days[step]
            points.append(StepPoint(step=step, date=_to_date(as_of, d), source=src,
                                    days_from_previous=None if prev is None else d - days[prev][0],
                                    latest_date=_to_date(as_of, latest[step]) if step in slack else None,
                                    slack_days=slack.get(step)))
            prev = step
        else:
            points.append(StepPoint(step=step, date=None, days_from_previous=None, source="missing"))

    edges = [(b, w) for _, b, w in g.edges(data="weight")]
    proj_edges = [(b, w) for b, w in edges if days[b][1] == "projected"]
    sig = days["signature_date"][0]
    flags = sorted(sim.flags) + [f"negative_duration_{p.step}" for p in points
                                 if p.days_from_previous is not None and p.days_from_previous < 0]
    return CriticalPathResult(
        lot_id=lot.id, n=lot.n, status=lot.status, critical_path=critical, steps=points,
        projected_signature=_to_date(as_of, sig), j120=_to_date(as_of, j120),
        slack_days=None if j120 is None else j120 - sig,
        bottleneck_step=max(edges, key=lambda e: e[1])[0] if edges else None,
        remaining_bottleneck_step=max(proj_edges, key=lambda e: e[1])[0] if proj_edges else None,
        flags=flags,
    )


def lot_risk(lot: TenderLot, as_of: date, s: ORSettings, samples: dict[str, np.ndarray],
             cal: Calendars | None) -> LotRisk:
    j120 = day_of(lot.j120, as_of)
    base = dict(lot_id=lot.id, n=lot.n, lot=lot.lot, status=lot.status,
                j120=_to_date(as_of, j120), days_left=j120, current_step=None, elapsed_days=None)
    if lot.status not in OPEN_STATUSES:
        return LotRisk(**base, risk=None, simulated=False, label=result_label(False), flags=["not_open"])
    if j120 is not None and j120 < 0:
        return LotRisk(**base, risk=1.0, simulated=False, label=result_label(False), flags=["expired"])
    missing = (["missing_j120"] if j120 is None else []) + (
        ["missing_step_dates"] if lot_state(lot, as_of) is None else [])
    if missing:
        return LotRisk(**base, risk=None, simulated=False, label=result_label(False), flags=missing)
    sim = simulate_lot(lot, as_of, s, samples, cal, lot_uniforms(lot, s.seed, s.n_runs))
    sig = sim.days["signature_date"]
    p10, p50, p90 = (int(x) for x in np.quantile(sig, [0.1, 0.5, 0.9], method="lower"))
    base.update(current_step=sim.current_step, elapsed_days=sim.elapsed_days)
    return LotRisk(**base, risk=round(float(np.mean(sig > j120)), 4), simulated=True,
                   signature_p10=_to_date(as_of, p10), signature_p50=_to_date(as_of, p50),
                   signature_p90=_to_date(as_of, p90), flags=sorted(sim.flags))
