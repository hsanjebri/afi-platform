"""Completion forecast per group of lots: the day the last open lot of the group is signed.

Each lot is simulated once with the shared Monte Carlo (fixed per-lot draws); a group's completion in a
run is the latest signature date among its forecastable lots. Lots that cannot be forecast are counted
by reason and never guessed. Bad data never raises: a failing lot is counted `simulation_error`."""
import logging
from datetime import timedelta

import numpy as np

from kernel.results import SIMULATED
from modules.proc_contracts.contract import STEPS, TenderLot
from modules.proc_or import service
from modules.proc_or.contract import (MAX_FORECAST_LOTS, OPEN_STATUSES, CompletionForecast, ForecastSkip,
                                      GroupForecast, ORSettings)
from modules.proc_or.durations import THIN_SAMPLES
from modules.proc_or.simulate import lot_state, lot_uniforms, simulate_lot

log = logging.getLogger(__name__)

# step a status implies has been reached (same reading as proc_contracts derive_status)
IMPLIED_STEP = {
    "published": "opening", "opened": "opening", "under_evaluation": "sent_for_evaluation",
    "evaluated": "evaluation_report", "at_commission": "commission_submission",
    "approved_waiting_signature": "board_date",
}


def _has_gap(lot: TenderLot) -> bool:
    if getattr(lot, "opening") is None:
        return True
    known = [j for j, s in enumerate(STEPS) if getattr(lot, s) is not None]
    return any(getattr(lot, STEPS[j]) is None for j in range(STEPS.index("opening"), known[-1]))


def _out_of_order(lot: TenderLot) -> bool:
    return any(a is not None and b is not None and b.date() < a.date()
               for a, b in zip((getattr(lot, s) for s in STEPS), (getattr(lot, s) for s in STEPS[1:])))


def _inconsistent(lot: TenderLot) -> bool:
    implied = STEPS.index(IMPLIED_STEP[lot.status])
    return getattr(lot, STEPS[implied]) is None or any(
        getattr(lot, s) is not None for s in STEPS[implied + 1:])


def completion_forecast(groups: dict[str, list[str]], lots: list[TenderLot], as_of=None,
                        settings: ORSettings | None = None) -> CompletionForecast:
    s = settings or ORSettings()
    by_id = {t.id: t for t in lots}
    distinct: set[str] = set()
    for key, ids in groups.items():
        if len(set(ids)) != len(ids):
            raise ValueError(f"repeated lot id in group {key!r}")
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            raise ValueError(f"unknown lot id {unknown[0]!r} in group {key!r}")
        distinct.update(ids)
    if len(distinct) > MAX_FORECAST_LOTS:
        raise ValueError(f"at most {MAX_FORECAST_LOTS} distinct lot ids per call")

    ctx = service.build_context(s, lots=lots, plan=[], as_of=as_of)
    # lot id -> (skip reason, None) or (None, (signature days per run, remaining steps, flags))
    outcome: dict[str, tuple[ForecastSkip | None, tuple | None]] = {}

    def classify(lot: TenderLot) -> tuple[ForecastSkip | None, tuple | None]:
        if lot.status not in OPEN_STATUSES:
            return "not_open", None
        if lot.j120 is not None and ctx.as_of > lot.j120.date():
            return "expired", None
        if _has_gap(lot):
            return "missing_dates", None
        if _out_of_order(lot):
            return "out_of_order", None
        if _inconsistent(lot):
            return "inconsistent", None
        st = lot_state(lot, ctx.as_of)
        u = lot_uniforms(lot, s.seed, s.n_runs)
        res = simulate_lot(lot, ctx.as_of, ctx.settings, ctx.samples, ctx.cal, u)
        if res is None:
            return "missing_dates", None
        sig = res.days.get("signature_date")
        if st is None or sig is None:
            return "inconsistent", None
        return None, (np.asarray(sig), STEPS[st.k + 1:], set(res.flags))

    out_groups = []
    for key, ids in groups.items():
        skipped: dict[ForecastSkip, int] = {}
        arrays, thin, flags = [], set(), set()
        for i in ids:
            if i not in outcome:
                try:
                    outcome[i] = classify(by_id[i])
                except Exception as exc:
                    log.warning("completion forecast: lot %s failed (%s)", i, type(exc).__name__)
                    outcome[i] = ("simulation_error", None)
            reason, sim = outcome[i]
            if reason is not None:
                skipped[reason] = skipped.get(reason, 0) + 1
                continue
            sig, remaining, lot_flags = sim
            arrays.append(sig)
            flags |= lot_flags
            thin |= {st for st in remaining if len(ctx.samples.get(st, ())) < THIN_SAMPLES}
        p = [None, None, None]
        if arrays:
            q = np.quantile(np.max(np.vstack(arrays), axis=0), [0.1, 0.5, 0.9], method="lower")
            p = [ctx.as_of + timedelta(days=int(x)) for x in q]
        thin_steps = [st for st in STEPS if st in thin]
        out_groups.append(GroupForecast(
            key=key, lots=len(ids), forecast_lots=len(arrays), not_forecast=skipped,
            p10=p[0], p50=p[1], p90=p[2], thin_steps=thin_steps, simulated=bool(thin_steps),
            label=SIMULATED if thin_steps else None, flags=sorted(flags)))
    return CompletionForecast(
        as_of=ctx.as_of, n_runs=s.n_runs, seed=s.seed, thin_threshold=THIN_SAMPLES,
        observed_samples={st: len(arr) for st, arr in ctx.samples.items()}, groups=out_groups)
