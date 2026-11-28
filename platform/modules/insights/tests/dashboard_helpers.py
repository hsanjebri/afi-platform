"""Builders for dashboard tests: in-memory lots, risks, plan lines and contexts, no I/O."""
from datetime import date, datetime, time, timedelta

from modules.insights.contract import DashboardFilters
from modules.insights.dashboard_context import DashboardContext, select_lots
from modules.proc_contracts.contract import Alert, PlanItem, PlanMatch, PlanMatchReport, StepGap, TenderLot
from modules.proc_or.contract import LotRisk, ORSettings, RunInfo

AS_OF = date(2026, 11, 27)
MILESTONE_OFFSETS = {"j60": 61, "j120_minus_45": 76, "j90": 91, "j120": 121}


def at(offset: int, as_of: date = AS_OF) -> datetime:
    """The day `offset` days from `as_of`, as the naive datetime lots carry."""
    return datetime.combine(as_of + timedelta(days=offset), time())


def lot(n: int, status: str = "published", lot_index: int | None = None, zone: str | None = None,
        directorate: str | None = None, nature: str | None = None, blank: tuple[str, ...] = (),
        **step_day_offsets: int | None) -> TenderLot:
    """A lot; step dates are day offsets from AS_OF (opening=-10). J milestones follow the opening
    (+61 / +76 / +91 / +121 days) and are absent without one. `blank` sets the named fields to None last."""
    fields: dict = {k: (None if v is None else at(v)) for k, v in step_day_offsets.items()}
    opening = fields.get("opening")
    if opening is not None:
        for key, days in MILESTONE_OFFSETS.items():
            fields.setdefault(key, opening + timedelta(days=days))
    built = TenderLot(
        id=str(n) if lot_index is None else f"{n}.{lot_index}", n=n, lot_index=lot_index, status=status,
        zone=zone, directorate=directorate, nature=nature, reference=f"REF-{n}", **fields)
    if not blank:
        return built
    return built.model_copy(update={name: None for name in blank})


def _day(value: int | date) -> date:
    return value if isinstance(value, date) else AS_OF + timedelta(days=value)


def risk(of: TenderLot, p10: int | date, p50: int | date, p90: int | date, blank: tuple[str, ...] = (),
         value: float | None = 0.5) -> LotRisk:
    """A simulated risk for a lot; percentiles are dates or day offsets from AS_OF."""
    built = LotRisk(
        lot_id=of.id, n=of.n, lot=of.lot, status=of.status, j120=of.j120.date() if of.j120 else None,
        days_left=None, risk=value, simulated=True, current_step=None, elapsed_days=None,
        signature_p10=_day(p10), signature_p50=_day(p50), signature_p90=_day(p90))
    return built.model_copy(update={name: None for name in blank}) if blank else built


def plan_item(n: int, kind: str = "tender", **planned_months: str | None) -> PlanItem:
    """A plan line; a step left out is absent, `step=None` is a null month."""
    return PlanItem(id=f"{kind}-{n}", n=n, kind=kind, object=f"Plan line {n}", planned=dict(planned_months))


def match(n: int, plan_n: int | None, status: str = "confirmed", steps: tuple[StepGap, ...] = ()) -> PlanMatch:
    return PlanMatch(n=n, plan_n=plan_n, status=status, decided_by_person=status == "confirmed",
                     kind="tender", steps=list(steps))


def run_info(thin_steps: tuple[str, ...] = (), settings: ORSettings | None = None, as_of: date = AS_OF) -> RunInfo:
    settings = settings or ORSettings()
    return RunInfo(as_of=as_of, n_runs=settings.n_runs, seed=settings.seed, assumptions=[], data_anomalies=[],
                   observed_samples={}, thin_steps=list(thin_steps), settings=settings)


def context(lots: list[TenderLot], plan: tuple[PlanItem, ...] = (), matches: list[PlanMatch] | PlanMatchReport | None = None,
            alerts: tuple[Alert, ...] = (), risks: dict[str, LotRisk] | None = None,
            failures: dict[str, str] | None = None, steps: dict[str, str | None] | None = None,
            filters: DashboardFilters | None = None,
            include_risk: bool = True, as_of: date = AS_OF) -> DashboardContext:
    """A DashboardContext built without I/O; the selection goes through select_lots."""
    filters = filters or DashboardFilters()
    selected, undated_excluded = select_lots(lots, filters)
    if matches is None:
        matches = []
    if not isinstance(matches, PlanMatchReport):
        matches = PlanMatchReport(tenders=list(matches), unmatched_plan_lines=[], consultations_excluded=0,
                                  to_decide=0)
    settings = ORSettings()
    return DashboardContext(
        as_of=as_of, filters=filters, include_risk=include_risk, all_lots=list(lots), lots=selected,
        undated_excluded=undated_excluded, plan=list(plan), matches=matches, alerts=list(alerts),
        risks=dict(risks or {}), risk_failures=dict(failures or {}),
        blocking_steps=dict(steps or {}),
        run_info=run_info(settings=settings, as_of=as_of) if include_risk else None, settings=settings)
