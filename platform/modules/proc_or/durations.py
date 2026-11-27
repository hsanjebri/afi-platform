"""Observed step durations (calendar days) from AFI's 2026 tracking data."""
from collections.abc import Iterable

import numpy as np

from modules.proc_contracts.contract import STEPS, TenderLot
from modules.proc_or.contract import DataAnomaly

TRANSITIONS = list(zip(STEPS, STEPS[1:]))  # (previous step, step)


def observed_durations(lots: Iterable[TenderLot]) -> tuple[dict[str, np.ndarray], list[DataAnomaly]]:
    """Duration to reach each step from the previous one.
    One sample per tender (lots sharing the same dates count once); negatives are excluded."""
    seen: dict[str, dict[tuple, int]] = {step: {} for _, step in TRANSITIONS}
    anomalies: dict[tuple, DataAnomaly] = {}
    for t in lots:
        for prev, step in TRANSITIONS:
            a, b = getattr(t, prev), getattr(t, step)
            if not (a and b):
                continue
            d = (b.date() - a.date()).days
            if d < 0:
                anomalies[(t.n, step)] = DataAnomaly(
                    n=t.n, step=step, days=d,
                    note=f"{step} ({b.date()}) avant {prev} ({a.date()}) : exclu des durées observées")
                continue
            seen[step][(t.n, a.date(), b.date())] = d
    samples = {step: np.sort(np.fromiter(v.values(), dtype=np.int64)) for step, v in seen.items()}
    return samples, list(anomalies.values())
