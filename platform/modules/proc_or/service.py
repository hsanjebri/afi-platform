"""proc_or orchestration: data loading, default calendars, weights, risk, schedule, what-if."""
import logging
from dataclasses import dataclass
from datetime import date, timedelta
from difflib import SequenceMatcher
from statistics import median

import numpy as np

from kernel import clock
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import PlanItem, TenderLot
from modules.proc_or import assignment as assignment_solver
from modules.proc_or import plan_schedule as plan_solver
from modules.proc_or import scheduler
from modules.proc_or.contract import (
    MAX_LOTS_PER_CALL, NEEDS_BOARD, OPEN_STATUSES, Assignment, CurrentPractice, DataAnomaly, LotDelta, LotRisk,
    LotRiskBatch, LotRiskFailure, LotRiskStep, LotRiskStepBatch, ObservedStepDurations, ORSettings, RunInfo, StepDurationSamples, SaveResult, ScheduleRequest,
    AssignmentRequest, AssignmentResult, MonthLoad, PersonLoad, WorkAssignment, PlanScheduleRequest, PlanScheduleResult, PlanSlot, ProposalReason,
    ScheduleResult, Session, SessionLoad, TenderRisk, WhatIfRequest,
    WhatIfResult,
)
from modules.proc_or.durations import THIN_SAMPLES, TRANSITIONS, observed_durations, thin_steps
from modules.proc_or.risk import critical_path, lot_risk
from modules.proc_or.simulate import Calendars, day_of, simulate_lot, N_STEPS

PLAN_MATCH_MIN = 0.8

log = logging.getLogger(__name__)


@dataclass
class Context:
    lots: list[TenderLot]
    plan: list[PlanItem]
    as_of: date
    settings: ORSettings          # resolved: calendars explicit
    samples: dict[str, np.ndarray]
    anomalies: list[DataAnomaly]
    cal: Calendars | None
    default_calendars: dict[str, str]

    def run_info(self) -> RunInfo:
        return RunInfo(as_of=self.as_of, n_runs=self.settings.n_runs, seed=self.settings.seed,
                       assumptions=assumptions(self), data_anomalies=self.anomalies,
                       observed_samples={k: len(v) for k, v in self.samples.items()},
                       thin_steps=thin_steps(self.samples),
                       settings=self.settings)


# ---- settings / calendars ----------------------------------------------------
def default_commission_sessions(s: ORSettings, as_of: date) -> list[Session]:
    first = as_of + timedelta(days=7)
    return [Session(date=first + timedelta(days=k * s.commission_every_days), capacity=s.commission_capacity)
            for k in range(s.horizon_days // s.commission_every_days + 1)
            if k * s.commission_every_days + 7 <= s.horizon_days]


def last_board_date(lots: list[TenderLot], as_of: date) -> date | None:
    past = [t.board_date.date() for t in lots if t.board_date and t.board_date.date() <= as_of]
    return max(past) if past else None


def default_board_sessions(s: ORSettings, as_of: date, anchor: date | None) -> list[Session]:
    d = anchor or as_of
    out = []
    while d <= as_of + timedelta(days=s.horizon_days):
        if d > as_of:
            out.append(Session(date=d, capacity=s.board_capacity))
        d += timedelta(days=s.board_every_days)
    return out


def build_context(s: ORSettings, lots: list[TenderLot] | None = None, plan: list[PlanItem] | None = None,
                  as_of: date | None = None) -> Context:
    lots = contracts.list_tenders() if lots is None else lots
    plan = contracts.list_plan() if plan is None else plan
    as_of = as_of or clock.facts_date()
    defaults = {}
    upd = {}
    if s.use_session_calendars:
        if s.commission_sessions is None:
            upd["commission_sessions"] = default_commission_sessions(s, as_of)
            defaults["commission"] = f"tous les {s.commission_every_days} j à partir du {as_of + timedelta(days=7)}"
        anchor = last_board_date(lots, as_of)
        if s.board_sessions is None:
            upd["board_sessions"] = default_board_sessions(s, as_of, anchor)
            defaults["board"] = (f"tous les {s.board_every_days} j, ancré sur la dernière séance observée "
                                 f"({anchor})" if anchor else f"tous les {s.board_every_days} j")
    resolved = s.model_copy(update=upd)
    samples, anomalies = observed_durations(lots, as_of)
    return Context(lots, plan, as_of, resolved, samples, anomalies,
                   Calendars.from_settings(resolved, as_of), defaults)


def assumptions(ctx: Context) -> list[str]:
    s = ctx.settings
    lo, hi = s.signature_delay_days
    out = [
        "Durées observées 2026 uniquement (une observation par AO, lots dédupliqués) : résultats simulés.",
        f"Signature après CA : uniforme {lo}–{hi} jours (hypothèse : aucune date de signature dans les données AFI).",
        "Étape en cours plus longue que tous les cas observés : temps restant ~ uniforme [0, médiane observée] (hypothèse).",
    ]
    if s.use_session_calendars:
        for kind, label, cap in (("commission", "Commission", s.commission_capacity),
                                 ("board", "Conseil d'administration", s.board_capacity)):
            sessions = s.commission_sessions if kind == "commission" else s.board_sessions
            if kind in ctx.default_calendars:
                out.append(f"{label} : séances {ctx.default_calendars[kind]}, capacité {cap} dossiers "
                           "(hypothèse, à confirmer avec AFI).")
            else:
                out.append(f"{label} : calendrier fourni ({len(sessions or [])} séances).")
        out.append(f"Délai minimal rapport → commission {s.commission_prep_days} j, commission → CA "
                   f"{s.board_lead_days} j (hypothèse).")
        out.append("Monte Carlo : capacité des séances ignorée (gérée par l'ordonnanceur).")
    else:
        out.append("Commission et CA : durées observées 2026 (pas de calendrier de séances).")
    if s.evaluation_factor != 1 or s.evaluation_max_days is not None:
        out.append(f"Scénario évaluation : durée × {s.evaluation_factor}"
                   + (f", plafonnée à {s.evaluation_max_days} j" if s.evaluation_max_days is not None else "")
                   + " ; une évaluation déjà au-delà du plafond se clôt à la date du jour.")
    return out


# ---- risk ---------------------------------------------------------------------
def _risks(ctx: Context, lots: list[TenderLot]) -> list[LotRisk]:
    return [lot_risk(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal) for t in lots]


def tender_risk(n: int, s: ORSettings, ctx: Context | None = None) -> TenderRisk | None:
    ctx = ctx or build_context(s)
    lots = [t for t in ctx.lots if t.n == n]
    if not lots:
        return None
    risks = _risks(ctx, lots)
    paths = [cp for t in lots if t.status in OPEN_STATUSES
             if (cp := critical_path(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal))]
    values = [r.risk for r in risks if r.risk is not None]
    return TenderRisk(n=n, risk=max(values) if values else None, lots=risks,
                      critical_paths=paths, run=ctx.run_info())


def open_lot_risks(s: ORSettings, ctx: Context | None = None) -> tuple[list[LotRisk], RunInfo]:
    ctx = ctx or build_context(s)
    return _risks(ctx, [t for t in ctx.lots if t.status in OPEN_STATUSES]), ctx.run_info()


def lot_risks_for(lot_ids: list[str], s: ORSettings, lots: list[TenderLot] | None = None,
                  as_of: date | None = None) -> LotRiskBatch:
    ctx = build_context(s, lots=lots, as_of=as_of)
    by_id = {t.id: t for t in ctx.lots}
    risks, failed = [], []
    for lot_id in lot_ids:
        t = by_id.get(lot_id)
        if t is None:
            failed.append(LotRiskFailure(lot_id=lot_id, error="not_found"))
            continue
        try:
            risks.append(lot_risk(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal))
        except Exception as exc:
            log.warning("risk not computed for lot %s: %s", lot_id, type(exc).__name__)
            failed.append(LotRiskFailure(lot_id=lot_id, error=type(exc).__name__))
    return LotRiskBatch(risks=risks, failed=failed, run_info=ctx.run_info())


def lot_risks_and_steps(lot_ids: list[str], s: ORSettings, lots: list[TenderLot] | None = None,
                        as_of: date | None = None) -> LotRiskStepBatch:
    if len(lot_ids) > MAX_LOTS_PER_CALL:
        raise ValueError(f"{len(lot_ids)} lot ids asked, at most {MAX_LOTS_PER_CALL} per call")
    if len(set(lot_ids)) != len(lot_ids):
        raise ValueError(f"lot ids must be distinct ({len(lot_ids) - len(set(lot_ids))} repeated)")
    ctx = build_context(s, lots=lots, as_of=as_of)
    by_id = {t.id: t for t in ctx.lots}
    out, failed = [], []
    for lot_id in lot_ids:
        t = by_id.get(lot_id)
        if t is None:
            failed.append(LotRiskFailure(lot_id=lot_id, error="not_found"))
            continue
        try:
            risk = lot_risk(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal)
        except Exception as exc:
            log.warning("risk not computed for lot %s: %s", lot_id, type(exc).__name__)
            failed.append(LotRiskFailure(lot_id=lot_id, error=type(exc).__name__))
            continue
        path, path_error = None, None
        if t.status in OPEN_STATUSES:
            try:
                path = critical_path(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal)
            except Exception as exc:
                log.warning("critical path not computed for lot %s: %s", lot_id, type(exc).__name__)
                path_error = type(exc).__name__
        out.append(LotRiskStep(lot_id=lot_id, risk=risk, critical_path=path, path_error=path_error))
    return LotRiskStepBatch(lots=out, failed=failed, run_info=ctx.run_info())


def observed_step_durations(lots: list[TenderLot], as_of: date | None = None) -> ObservedStepDurations:
    samples, anomalies = observed_durations(lots, as_of)
    return ObservedStepDurations(
        steps=[StepDurationSamples(step=step, days=[int(x) for x in samples[step]]) for _, step in TRANSITIONS],
        anomalies=anomalies, thin_threshold=THIN_SAMPLES)


# ---- weights ------------------------------------------------------------------
def lot_weights(lots: list[TenderLot], plan: list[PlanItem]) -> dict[str, tuple[int, str]]:
    """kDT weight: contract amount, else plan estimate (object match >= 0.8, split across lots),
    else median of known contract amounts."""
    known = [t.amount_tnd for t in lots if t.amount_tnd]
    med = median(known) / 1000 if known else 1.0
    lots_per_tender: dict[int, int] = {}
    for t in lots:
        lots_per_tender[t.n] = lots_per_tender.get(t.n, 0) + 1
    out = {}
    for t in lots:
        if t.amount_tnd:
            kdt, src = t.amount_tnd / 1000, "contract_amount"
        else:
            best, ratio = None, 0.0
            for p in plan:
                r = SequenceMatcher(None, p.object, t.object or "").ratio()
                if r > ratio and p.estimated_cost_kdt:
                    best, ratio = p, r
            if best and ratio >= PLAN_MATCH_MIN:
                kdt = best.estimated_cost_kdt / lots_per_tender[t.n]
                src = f"plan_estimate:{best.id}:match={ratio:.2f}"
            else:
                kdt, src = med, "median_known_amounts"
        out[t.id] = (max(1, round(kdt)), src)
    return out


# ---- schedule -----------------------------------------------------------------
def _signature_median(s: ORSettings) -> int:
    lo, hi = s.signature_delay_days
    return lo + min(int(0.5 * (hi - lo + 1)), hi - lo)


def _schedule(ctx: Context, lot_ids: list[str] | None = None) -> ScheduleResult:
    s, as_of = ctx.settings, ctx.as_of
    pool = [t for t in ctx.lots if t.status in NEEDS_BOARD and t.board_date is None
            and (lot_ids is None or t.id in lot_ids)]
    already = [t.id for t in pool if day_of(t.j120, as_of) is not None and day_of(t.j120, as_of) < 0]
    weights = lot_weights(ctx.lots, ctx.plan)
    cands, lots_by_id, missing = [], {}, []
    half = np.full((N_STEPS, 1), 0.5)
    for t in pool:
        if t.id in already:
            continue
        if day_of(t.j120, as_of) is None:
            missing.append(t.id)
            continue
        needs_c = t.commission_submission is None
        if needs_c:
            report = day_of(t.evaluation_report, as_of)
            if report is None:
                sim = simulate_lot(t, as_of, s, ctx.samples, ctx.cal, half)
                if sim is None:
                    missing.append(t.id)
                    continue
                report = int(sim.days["evaluation_report"][0])
            release = max(report + s.commission_prep_days, 0)
        else:
            release = max(day_of(t.commission_submission, as_of) + s.board_lead_days, 0)
        cands.append(scheduler.Candidate(t.id, needs_c, release, day_of(t.j120, as_of), weights[t.id][0]))
        lots_by_id[t.id] = t

    days = lambda xs: [((x.date - as_of).days, x.capacity) for x in sorted(xs or [], key=lambda x: x.date)
                       if x.date >= as_of]
    comm, board = days(s.commission_sessions), days(s.board_sessions)
    sig = _signature_median(s)
    sol = scheduler.solve(cands, comm, board, s.board_lead_days, sig, s.seed, s.solver_time_limit_s)
    now = scheduler.first_come(cands, comm, board, s.board_lead_days, sig)

    to_date = lambda d: None if d is None else as_of + timedelta(days=d)

    def plan(solution: scheduler.Solution) -> tuple[list[Assignment], list[SessionLoad]]:
        out = []
        for c in cands:
            t, slot = lots_by_id[c.lot_id], solution.slots.get(c.lot_id)
            w, src = weights[c.lot_id]
            out.append(Assignment(
                lot_id=c.lot_id, n=t.n, j120=to_date(c.j120_day), needs_commission=c.needs_commission,
                release_date=to_date(c.release_day),
                commission_session=to_date(slot.commission_day) if slot else None,
                board_session=to_date(slot.board_day) if slot else None,
                projected_signature=to_date(slot.board_day + sig) if slot and slot.board_day is not None else None,
                expired=slot.expired if slot else True, waiting_days=slot.waiting if slot else None,
                weight_kdt=w, weight_source=src, flags=slot.flags if slot else ["not_solved"]))
        load = ([SessionLoad(kind="commission", date=to_date(d), capacity=cap, used=u)
                 for (d, cap), u in zip(comm, solution.commission_used)]
                + [SessionLoad(kind="board", date=to_date(d), capacity=cap, used=u)
                   for (d, cap), u in zip(board, solution.board_used)])
        return out, load

    def totals(out: list[Assignment]) -> dict:
        exp = [a for a in out if a.expired]
        return dict(expired_count=len(exp), expired_weight_kdt=sum(a.weight_kdt for a in exp),
                    total_weighted_waiting=sum(a.weight_kdt * (a.waiting_days or 0) for a in out))

    out, load = plan(sol)
    now_out, now_load = plan(now)
    expired_opt = {a.lot_id for a in out if a.expired}
    expired_now = {a.lot_id for a in now_out if a.expired}
    current = CurrentPractice(
        assignments=now_out, session_load=now_load, **totals(now_out),
        saved_by_optimisation=[a.lot_id for a in now_out if a.lot_id in expired_now - expired_opt],
        lost_by_optimisation=[a.lot_id for a in now_out if a.lot_id in expired_opt - expired_now])
    return ScheduleResult(solver_status=sol.status, assignments=out, **totals(out), already_expired=already, missing_dates=missing,
                          session_load=load, run=ctx.run_info(), current_practice=current)


def schedule(req: ScheduleRequest, ctx: Context | None = None) -> ScheduleResult:
    return _schedule(ctx or build_context(req.settings, as_of=req.as_of), req.lot_ids)


# ---- what-if ------------------------------------------------------------------
def _merge_sessions(base: list[Session] | None, extra: list[Session]) -> list[Session]:
    by_date: dict[date, int] = {x.date: x.capacity for x in base or []}
    for x in extra:
        by_date[x.date] = max(by_date.get(x.date, 0), x.capacity)
    return [Session(date=d, capacity=c) for d, c in sorted(by_date.items())]


def apply_changes(base: ORSettings, req: WhatIfRequest) -> ORSettings:
    ch = req.changes
    upd = {k: v for k, v in ch.model_dump(exclude={"extra_commission_sessions", "extra_board_sessions",
                                                   "commission_sessions", "board_sessions"}).items()
           if v is not None}
    new = base.model_copy(update=upd)
    comm = ch.commission_sessions if ch.commission_sessions is not None else new.commission_sessions
    board = ch.board_sessions if ch.board_sessions is not None else new.board_sessions
    # capacity change applies to every session of the calendar
    if ch.commission_capacity is not None:
        comm = [Session(date=x.date, capacity=ch.commission_capacity) for x in comm or []]
    if ch.board_capacity is not None:
        board = [Session(date=x.date, capacity=ch.board_capacity) for x in board or []]
    return new.model_copy(update={"commission_sessions": _merge_sessions(comm, ch.extra_commission_sessions),
                                  "board_sessions": _merge_sessions(board, ch.extra_board_sessions)})


def what_if(req: WhatIfRequest, lots: list[TenderLot] | None = None, plan: list[PlanItem] | None = None,
            as_of: date | None = None) -> WhatIfResult:
    old = build_context(req.base, lots, plan, as_of)
    new = build_context(apply_changes(old.settings, req), old.lots, old.plan, old.as_of)
    new.default_calendars = {}  # scenario calendars are explicit
    open_lots = [t for t in old.lots if t.status in OPEN_STATUSES]
    r_old, r_new = _risks(old, open_lots), _risks(new, open_lots)
    th = req.risk_threshold
    deltas = []
    for a, b in zip(r_old, r_new):
        delta = None if a.risk is None or b.risk is None else round(b.risk - a.risk, 4)
        saved = a.risk is not None and b.risk is not None and a.risk >= th and b.risk < th
        deltas.append(LotDelta(lot_id=a.lot_id, n=a.n, old_risk=a.risk, new_risk=b.risk, delta=delta,
                               saved=saved, old_simulated=a.simulated, new_simulated=b.simulated,
                               flags=a.flags if a.risk is None else []))
    s_old, s_new = _schedule(old), _schedule(new)
    exp_new = {a.lot_id: a.expired for a in s_new.assignments}
    return WhatIfResult(
        as_of=old.as_of, risk_threshold=th, lots=deltas,
        expected_expirations_old=round(sum(r.risk for r in r_old if r.simulated), 3),
        expected_expirations_new=round(sum(r.risk for r in r_new if r.simulated), 3),
        saved_by_risk=[d.lot_id for d in deltas if d.saved],
        saved_by_schedule=[a.lot_id for a in s_old.assignments if a.expired and exp_new.get(a.lot_id) is False],
        old_schedule=s_old, new_schedule=s_new)


# ---- what would save this tender ------------------------------------------------
def save_tender(n: int, threshold: float, s: ORSettings, ctx: Context | None = None) -> list[SaveResult]:
    from modules.proc_or.save import save_lot
    ctx = ctx or build_context(s)
    return [save_lot(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal, threshold, assumptions(ctx))
            for t in ctx.lots if t.n == n]


def save_all(threshold: float, s: ORSettings, ctx: Context | None = None,
             as_of: date | None = None) -> list[SaveResult]:
    """Every open lot at or above the threshold (expired lots included: nothing left to save), plus every
    open lot whose risk could not be computed (status `missing_dates`). Read at `as_of` (None = facts date)."""
    from modules.proc_or.save import save_lot
    ctx = ctx or build_context(s, as_of=as_of)
    out = []
    for t in ctx.lots:
        if t.status not in OPEN_STATUSES:
            continue
        r = lot_risk(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal)
        if r.risk is None or r.risk >= threshold:
            out.append(save_lot(t, ctx.as_of, ctx.settings, ctx.samples, ctx.cal, threshold, assumptions(ctx)))
    return out


# ---- annual plan under capacity ------------------------------------------------
PLAN_RELEASE_STEP = "publish"   # the plan step that consumes a monthly seat (assumption, listed in the result)


def _plan_weight(item: PlanItem) -> int:
    return max(1, round((item.estimated_cost_kdt or 0) / 1000))


def plan_schedule(req: PlanScheduleRequest, items: list[PlanItem] | None = None) -> PlanScheduleResult:
    """Place each plan item in one capacity month inside its window. A proposal, nothing is applied."""
    items = contracts.list_plan() if items is None else items
    if req.item_ids is not None:
        wanted = set(req.item_ids)
        items = [i for i in items if i.id in wanted]
    capacity = sorted((c.month, c.seats) for c in req.capacity)
    idx = [plan_solver.month_index(m) for m, _ in capacity]
    cands = []
    for it in items:
        planned = it.planned.get(PLAN_RELEASE_STEP)
        if planned is None:
            options = [0]
            delay = {0: 0}
        else:
            p = plan_solver.month_index(planned)
            options = [i for i, k in enumerate(idx) if p <= k <= p + req.max_delay_months]
            delay = {i: idx[i] - p for i in options}
        cands.append(plan_solver.Candidate(it.id, planned, _plan_weight(it), options, delay))
    sol = plan_solver.solve(cands, capacity, req.max_delay_months, req.seed, req.solver_time_limit_s)

    slots, reasons, unscheduled = [], [], []
    for it in items:
        s = sol.slots.get(it.id) or plan_solver.Slot(None, None, ["solver_failed"])
        planned = it.planned.get(PLAN_RELEASE_STEP)
        slots.append(PlanSlot(item_id=it.id, n=it.n, kind=it.kind, planned_month=planned, scheduled_month=s.month,
                              delay_months=s.delay, cost_kdt=it.estimated_cost_kdt, flags=s.flags))
        if s.month is None:
            unscheduled.append(it.id)
            reasons.append(ProposalReason(item_id=it.id, code="no_capacity_in_horizon", text=(
                f"{it.id} : aucun mois avec un siège libre entre {planned} et {req.max_delay_months} mois plus tard.")))
        elif s.delay:
            reasons.append(ProposalReason(item_id=it.id, code="delayed_by_capacity", text=(
                f"{it.id} : décalé de {s.delay} mois ({planned} → {s.month}), les mois précédents sont pleins.")))
        elif planned is None:
            reasons.append(ProposalReason(item_id=it.id, code="no_planned_month", text=(
                f"{it.id} : pas de mois prévu au plan, placé au premier mois de capacité ({s.month}).")))
    load = [MonthLoad(month=m, capacity=c, used=u) for (m, c), u in zip(capacity, sol.month_used)]
    if not reasons:
        reasons.append(ProposalReason(code="all_on_time", text="Tous les postes tiennent dans leur mois prévu."))
    delayed = [s for s in slots if s.delay_months]
    flags = sorted({f for s in slots for f in s.flags})
    return PlanScheduleResult(
        proposal_rule=(f"Minimiser le retard pondéré par le montant (kDT), puis le retard total ; capacité mensuelle "
                       f"respectée ; retard maximal {req.max_delay_months} mois."),
        explanation=reasons,
        assumptions=["Capacités mensuelles fournies par la personne qui demande ; AFI n'en a fourni aucune.",
                     f"Le mois du plan retenu est celui de l'étape « {PLAN_RELEASE_STEP} » ; un poste occupe un siège.",
                     "Proposition à valider par une personne : rien n'est appliqué par Rassed."],
        flags=flags, solver_status=sol.status, slots=slots, unscheduled=unscheduled, month_load=load,
        delayed_count=len(delayed), total_delay_months=sum(s.delay_months or 0 for s in delayed))


# ---- workload assignment --------------------------------------------------------
def assign_work(req: AssignmentRequest) -> AssignmentResult:
    """Spread items over people under their capacity in days. A proposal, nothing is assigned."""
    caps = [p.capacity_days for p in req.people]
    sol = assignment_solver.solve([(i.id, i.effort_days) for i in req.items], caps, req.seed, req.solver_time_limit_s)
    assignments, reasons, unassigned = [], [], []
    for it in req.items:
        k = sol.person_of[it.id]
        flags = []
        if k is None:
            unassigned.append(it.id)
            if it.effort_days > max(caps):
                flags.append("exceeds_every_capacity")
                text = (f"{it.id} : {it.effort_days} j dépassent la capacité de chaque personne "
                        f"(maximum {max(caps)} j), non affecté.")
                code = "exceeds_every_capacity"
            else:
                code = "capacity_exhausted"
                text = f"{it.id} : {it.effort_days} j ne tiennent plus dans la capacité restante, non affecté."
            reasons.append(ProposalReason(item_id=it.id, code=code, text=text))
        else:
            who = req.people[k]
            reasons.append(ProposalReason(item_id=it.id, code="assigned", text=(
                f"{it.id} : {it.effort_days} j confiés à {who.id} (charge {sol.loads[k]} j sur {who.capacity_days} j).")))
        assignments.append(WorkAssignment(item_id=it.id, person_id=None if k is None else req.people[k].id,
                                          effort_days=it.effort_days, flags=flags))
    loads = [PersonLoad(person_id=p.id, capacity_days=p.capacity_days, load_days=sol.loads[i],
                        utilisation=round(sol.loads[i] / p.capacity_days, 4) if p.capacity_days else 0.0)
             for i, p in enumerate(req.people)]
    any_assigned = len(unassigned) < len(req.items)
    return AssignmentResult(
        proposal_rule=("Servir le maximum d'effort, puis minimiser la charge de la personne la plus chargée ; "
                       "à égalité, la première personne de la liste."),
        explanation=reasons,
        assumptions=["Capacités et charges fournies par la personne qui demande ; aucune donnée de personnel "
                     "n'existe dans Rassed.",
                     "Un poste est confié à une seule personne, sans fractionnement.",
                     "Proposition à valider par une personne : rien n'est affecté par Rassed."],
        flags=["unassigned_items"] if unassigned else [], solver_status=sol.status, assignments=assignments,
        loads=loads, unassigned=unassigned, makespan_days=max(sol.loads) if any_assigned else None)
