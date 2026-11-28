"""What would save this tender: the smallest set of actions that brings a lot's offer-expiry risk
under a threshold. Proposals only: nothing is scheduled or sent (BF18).

Levers, by effort: sign within K days after the board (1), evaluation report by a date (2), extra
commission session (3), extra board session (4). Lever subsets are tried by increasing total effort;
the search stops after the cheapest effort that saves the lot. Dates are scanned latest first and
bounded so that each one can still help before J120. A lot counts as saved only when the confirmed
risk is below the threshold by at least two Monte Carlo standard errors.
"""
from datetime import date, timedelta
from itertools import combinations, product

import numpy as np

from modules.proc_contracts.contract import TenderLot
from modules.proc_or.contract import (
    LEVER_EFFORT, OPEN_STATUSES, AlternativeKey, Lever, ORSettings, SaveAction, SaveOption, SaveResult, Session,
)
from modules.proc_or.risk import lot_risk
from modules.proc_or.simulate import Calendars, day_of, lot_uniforms, simulate_lot

MIN_NOTICE_DAYS = 3      # an extra session needs at least 3 days' notice (assumption)
SCREEN_RUNS = 1_000      # draws per scenario during the search
SAFE_RISK = 0.05         # a second, safer variant is proposed when one reaches this
MAX_OPTIONS = 3
CONFIRM_TRIES = 5

ALTERNATIVES = [
    "Vérifier avec le juriste la possibilité de demander aux soumissionnaires la prolongation de la "
    "validité de leurs offres (à confirmer).",
    "Préparer la relance de la consultation si la prolongation n'est pas possible.",
]
ALTERNATIVE_KEYS: list[AlternativeKey] = ["extend_offer_validity", "relaunch_consultation"]   # aligned with ALTERNATIVES


def search_assumptions(n_runs: int) -> list[str]:
    return [
        f"Séance supplémentaire : préavis minimal de {MIN_NOTICE_DAYS} jours (hypothèse).",
        f"Recherche sur {SCREEN_RUNS:,} tirages par scénario, options confirmées sur {n_runs:,} tirages."
        .replace(",", " "),
        "Propositions seulement : décider et organiser les séances revient à la Direction générale.",
    ]


# ---- levers -----------------------------------------------------------------------
def applicable_levers(lot: TenderLot, settings: ORSettings | None = None) -> list[Lever]:
    calendars = settings is None or settings.use_session_calendars
    out: list[Lever] = []
    if lot.signature_date is None:
        out.append("sign_within")
    if lot.sent_for_evaluation is not None and lot.evaluation_report is None and lot.commission_submission is None:
        out.append("report_by")
    if calendars and lot.commission_submission is None:
        out.append("commission_session")
    if calendars and lot.board_date is None:
        out.append("board_session")
    return out


def describe(lever: Lever, when: date | None = None, days: int | None = None) -> str:
    if lever == "sign_within":
        if days == 0:
            return "Signer le contrat le jour même du CA"
        return f"Signer le contrat au plus tard {days} jour{'s' if days > 1 else ''} après le CA"
    d = when.strftime("%d/%m/%Y")
    return {"report_by": f"Obtenir le rapport d'évaluation au plus tard le {d}",
            "commission_session": f"Tenir une séance de la commission le {d}",
            "board_session": f"Tenir une séance du conseil d'administration le {d}"}[lever]


def make_action(lever: Lever, as_of: date, value: int) -> SaveAction:
    """value: days after the board for sign_within, else day offset from as_of."""
    if lever == "sign_within":
        return SaveAction(lever=lever, days=value, description=describe(lever, days=value))
    when = as_of + timedelta(days=value)
    return SaveAction(lever=lever, on=when, description=describe(lever, when))


def apply_actions(settings: ORSettings, actions: list[SaveAction], lot: TenderLot, as_of: date) -> ORSettings:
    """Settings for one lot with the actions applied. `settings` must have explicit calendars
    (as built by service.build_context). Pure: the input settings are unchanged."""
    if settings.use_session_calendars and (settings.commission_sessions is None or settings.board_sessions is None):
        raise ValueError("resolve the session calendars first (service.build_context)")
    allowed = applicable_levers(lot, settings)
    upd: dict = {}
    comm, board = list(settings.commission_sessions or []), list(settings.board_sessions or [])
    for a in actions:
        if a.lever not in allowed:
            raise ValueError(f"{a.lever} does not apply to lot {lot.id}")
        if a.lever == "sign_within":
            if a.days is None or a.days < 0:
                raise ValueError("sign_within needs days >= 0")
            lo, hi = settings.signature_delay_days
            upd["signature_delay_days"] = (min(lo, a.days), min(hi, a.days))
        elif a.lever == "report_by":
            cap = (a.on - lot.sent_for_evaluation.date()).days if a.on else -1
            if a.on is None or a.on < as_of or cap < 0:
                raise ValueError("report_by needs a date on or after today")
            current = settings.evaluation_max_days
            upd["evaluation_max_days"] = cap if current is None else min(current, cap)
        else:
            if a.on is None or a.on < as_of + timedelta(days=MIN_NOTICE_DAYS):
                raise ValueError(f"an extra session needs at least {MIN_NOTICE_DAYS} days' notice")
            if a.lever == "commission_session":
                comm.append(Session(date=a.on, capacity=max(settings.commission_capacity, 1)))
            else:
                board.append(Session(date=a.on, capacity=max(settings.board_capacity, 1)))
    dedupe = lambda xs: sorted({x.date: x for x in xs}.values(), key=lambda x: x.date)
    if settings.use_session_calendars:
        upd |= {"commission_sessions": dedupe(comm), "board_sessions": dedupe(board)}
    return settings.model_copy(update=upd)


# ---- fast evaluation ----------------------------------------------------------------
def risk_under(lot: TenderLot, settings: ORSettings, as_of: date, samples: dict[str, np.ndarray],
               n_runs: int, cal: Calendars | None = None, u: np.ndarray | None = None) -> float:
    """P(signature after J120) for one lot. Same per-lot random numbers for every scenario."""
    if cal is None and settings.use_session_calendars:
        cal = Calendars.from_settings(settings, as_of)
    u = lot_uniforms(lot, settings.seed, n_runs) if u is None else u
    sig = simulate_lot(lot, as_of, settings, samples, cal, u).days["signature_date"]
    return float(np.mean(sig > day_of(lot.j120, as_of)))


def _scenario(s: ORSettings, cal: Calendars | None, subset: tuple, combo: tuple, lot: TenderLot,
              as_of: date) -> tuple[ORSettings, Calendars | None]:
    """Fast path of apply_actions for the search (no model validation, numpy calendars)."""
    upd: dict = {}
    comm, board = (cal.commission, cal.board) if cal is not None else (None, None)
    for lever, v in zip(subset, combo):
        if lever == "sign_within":
            lo, hi = s.signature_delay_days
            upd["signature_delay_days"] = (min(lo, v), min(hi, v))
        elif lever == "report_by":
            cap = v - day_of(lot.sent_for_evaluation, as_of)
            upd["evaluation_max_days"] = cap if s.evaluation_max_days is None else min(s.evaluation_max_days, cap)
        elif lever == "commission_session":
            comm = np.union1d(comm, [v])
        else:
            board = np.union1d(board, [v])
    return s.model_copy(update=upd), (Calendars(comm, board) if cal is not None else None)


def _values(lever: Lever, subset: tuple, s: ORSettings, j120: int) -> list[int]:
    """Useful values for a lever, latest (least demanding) first."""
    lo_sig, hi_sig = s.signature_delay_days
    min_sig = 0 if "sign_within" in subset else lo_sig
    lead = s.board_lead_days if s.use_session_calendars else 0
    prep = s.commission_prep_days if s.use_session_calendars else 0
    lo, hi = {"sign_within": (0, hi_sig - 1),
              "report_by": (0, j120 - prep - lead - min_sig),
              "commission_session": (MIN_NOTICE_DAYS, j120 - lead - min_sig),
              "board_session": (MIN_NOTICE_DAYS, j120 - min_sig)}[lever]
    if hi < lo:
        return []
    step = 2 if lever != "sign_within" and hi - lo > 40 else 1
    return list(range(hi, lo - 1, -step))


def _useful(subset: tuple, combo: tuple, s: ORSettings, j120: int) -> bool:
    v = dict(zip(subset, combo))
    if s.use_session_calendars:
        if "report_by" in v and "commission_session" in v and v["commission_session"] < v["report_by"] + s.commission_prep_days:
            return False
        if "commission_session" in v and "board_session" in v and v["board_session"] < v["commission_session"] + s.board_lead_days:
            return False
    if "board_session" in v and "sign_within" in v and v["sign_within"] > j120 - v["board_session"]:
        return False
    return True


def search(lot: TenderLot, as_of: date, s: ORSettings, samples: dict[str, np.ndarray],
           cal: Calendars | None, threshold: float):
    """Screen lever subsets by effort. Returns ({subset: [(slack, combo, risk)]}, evaluated, best)."""
    levers = applicable_levers(lot, s)
    subsets = sorted((c for r in range(1, len(levers) + 1) for c in combinations(levers, r)),
                     key=lambda c: (sum(LEVER_EFFORT[x] for x in c), len(c)))
    j120 = day_of(lot.j120, as_of)
    u = lot_uniforms(lot, s.seed, SCREEN_RUNS)
    saving: dict[tuple, list] = {}
    evaluated, found = 0, None
    best = (1.0, None, None)
    for subset in subsets:
        effort = sum(LEVER_EFFORT[x] for x in subset)
        if found is not None and effort > found:
            break
        grids = [_values(x, subset, s, j120) for x in subset]
        if not all(grids):
            continue
        for combo in product(*grids):
            if not _useful(subset, combo, s, j120):
                continue
            s2, cal2 = _scenario(s, cal, subset, combo, lot, as_of)
            r = risk_under(lot, s2, as_of, samples, SCREEN_RUNS, cal2, u)
            evaluated += 1
            if r < best[0] or (r == best[0] and best[1] is None):
                best = (r, subset, combo)
            if r < threshold:
                saving.setdefault(subset, []).append((sum(combo), combo, r))
        if subset in saving and found is None:
            found = effort
    return saving, evaluated, best


# ---- one lot ------------------------------------------------------------------------
def clearly_below(risk: float, threshold: float, n_runs: int) -> bool:
    """Below the threshold by at least two Monte Carlo standard errors (not by sampling luck)."""
    se = (risk * (1 - risk) / n_runs) ** 0.5
    return risk + 2 * se < threshold


def _confirm(lot, as_of, s, samples, subset, combo) -> SaveOption:
    actions = [make_action(x, as_of, v) for x, v in zip(subset, combo)]
    s2 = apply_actions(s, actions, lot, as_of)
    cal2 = Calendars.from_settings(s2, as_of)
    r = lot_risk(lot, as_of, s2, samples, cal2)
    return SaveOption(actions=actions, effort=sum(LEVER_EFFORT[x] for x in subset), risk=r.risk,
                      signature_p50=r.signature_p50)


def save_lot(lot: TenderLot, as_of: date, s: ORSettings, samples: dict[str, np.ndarray],
             cal: Calendars | None, threshold: float, assumptions: list[str]) -> SaveResult:
    """`s` must be resolved (explicit calendars), as in service.build_context."""
    base = dict(lot_id=lot.id, n=lot.n, threshold=threshold,
                assumptions=assumptions + search_assumptions(s.n_runs))
    current = lot_risk(lot, as_of, s, samples, cal)
    base |= dict(current_risk=current.risk, current_simulated=current.simulated)
    if lot.status not in OPEN_STATUSES:
        return SaveResult(**base, status="not_open")
    if "expired" in current.flags:
        return SaveResult(**base, status="expired", alternatives=ALTERNATIVES,
                          alternative_keys=ALTERNATIVE_KEYS)
    if current.risk is None:
        return SaveResult(**base, status="missing_dates", flags=current.flags)
    if current.risk < threshold:
        return SaveResult(**base, status="already_safe")

    saving, evaluated, best = search(lot, as_of, s, samples, cal, threshold)
    options: list[SaveOption] = []
    for subset, found in saving.items():
        found.sort(key=lambda x: (-x[0], x[2]))          # latest dates first, then lower risk
        minimal = None
        for _, combo, _ in found[:CONFIRM_TRIES]:         # screening noise: confirm at full runs
            opt = _confirm(lot, as_of, s, samples, subset, combo)
            if clearly_below(opt.risk, threshold, s.n_runs):
                minimal = opt
                break
        if minimal is None:
            continue
        options.append(minimal)
        safe = next((c for _, c, r in found if r < SAFE_RISK), None)
        if safe is not None and minimal.risk >= SAFE_RISK:
            opt = _confirm(lot, as_of, s, samples, subset, safe)
            if opt.risk < SAFE_RISK:
                options.append(opt)
    slack = lambda o: sum((a.on - as_of).days if a.on else a.days for a in o.actions)
    options.sort(key=lambda o: (o.effort, -slack(o), o.risk))
    if options:
        return SaveResult(**base, status="saved", options=options[:MAX_OPTIONS], evaluated_scenarios=evaluated)
    attempt = [_confirm(lot, as_of, s, samples, best[1], best[2])] if best[1] else []
    return SaveResult(**base, status="cannot_save", options=attempt, alternatives=ALTERNATIVES,
                      alternative_keys=ALTERNATIVE_KEYS,
                      evaluated_scenarios=evaluated)
