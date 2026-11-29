"""proc_or public contract: critical path, offer-expiry risk, commission scheduler, what-if.

All results are computed by code from AFI's 2026 data plus explicit settings; results built on
thin data carry label "simulé".
"""
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, computed_field, model_validator

from kernel.health import ModuleHealth
from kernel.results import SIMULATED, RuleKind, RuleStatus
from modules.proc_contracts.contract import PlanItem, TenderLot
from modules.proc_or import critical as critical_rule
from modules.proc_or.display import format_risk, result_label

SCHEMA = "proc_or"  # reserved: results are computed on demand

OPEN_STATUSES = ("published", "opened", "under_evaluation", "evaluated", "at_commission",
                 "approved_waiting_signature")
NEEDS_BOARD = ("published", "opened", "under_evaluation", "evaluated", "at_commission")
MAX_LOTS_PER_CALL = 200  # most distinct lot ids one lot_risks_and_steps call accepts
CRITICAL_THRESHOLD: float = critical_rule.CRITICAL_THRESHOLD   # one rule for the synthesis and the briefing


class Session(BaseModel):
    date: date
    capacity: int = Field(ge=0)


class ORSettings(BaseModel):
    n_runs: int = Field(10_000, ge=100, le=200_000)
    seed: int = 42
    # evaluation levers (what-if): total evaluation = min(observed x factor, max_days)
    evaluation_factor: float = Field(1.0, gt=0)
    evaluation_max_days: int | None = Field(None, ge=0)
    # no signature date in AFI data: assumption, uniform whole days after board (or today)
    signature_delay_days: tuple[int, int] = (3, 15)
    commission_prep_days: int = Field(3, ge=0)   # report -> earliest commission session
    board_lead_days: int = Field(7, ge=0)        # commission session -> earliest board session
    # session calendars; None = default calendar generated from the settings below
    use_session_calendars: bool = True
    commission_sessions: list[Session] | None = None
    board_sessions: list[Session] | None = None
    commission_every_days: int = Field(14, ge=1)
    commission_capacity: int = Field(5, ge=0)
    board_every_days: int = Field(28, ge=1)
    board_capacity: int = Field(10, ge=0)
    horizon_days: int = Field(180, ge=7, le=730)
    solver_time_limit_s: float = Field(10.0, gt=0)

    @model_validator(mode="after")
    def _check(self) -> "ORSettings":
        lo, hi = self.signature_delay_days
        if not 0 <= lo <= hi:
            raise ValueError("signature_delay_days must be (min, max) with 0 <= min <= max")
        return self


class ORSettingsChanges(BaseModel):
    """What-if levers: any field left None keeps the base value."""
    evaluation_factor: float | None = Field(None, gt=0)
    evaluation_max_days: int | None = Field(None, ge=0)
    signature_delay_days: tuple[int, int] | None = None
    commission_prep_days: int | None = Field(None, ge=0)
    board_lead_days: int | None = Field(None, ge=0)
    commission_capacity: int | None = Field(None, ge=0)
    board_capacity: int | None = Field(None, ge=0)
    commission_sessions: list[Session] | None = None   # replaces the calendar
    board_sessions: list[Session] | None = None
    extra_commission_sessions: list[Session] = []      # added to the calendar
    extra_board_sessions: list[Session] = []


class DataAnomaly(BaseModel):
    n: int
    step: str
    days: int
    note: str


class StepPoint(BaseModel):
    step: str
    date: date | None
    days_from_previous: int | None
    source: Literal["actual", "projected", "missing"]
    latest_date: date | None = None   # latest date keeping signature <= J120 (CPM backward pass)
    slack_days: int | None = None


class CriticalPathResult(BaseModel):
    lot_id: str
    n: int
    status: str
    critical_path: list[str]
    steps: list[StepPoint]
    projected_signature: date | None
    j120: date | None
    slack_days: int | None             # J120 - projected signature
    bottleneck_step: str | None        # longest step (actual or projected)
    remaining_bottleneck_step: str | None
    label: str = SIMULATED
    flags: list[str] = []


class LotRisk(BaseModel):
    lot_id: str
    n: int
    lot: str | None
    status: str
    j120: date | None
    days_left: int | None
    risk: float | None                 # P(signature after J120)
    simulated: bool
    label: str = SIMULATED             # "simulé" when simulated, "constaté" for facts
    current_step: str | None
    elapsed_days: int | None
    signature_p10: date | None = None
    signature_p50: date | None = None
    signature_p90: date | None = None
    flags: list[str] = []

    @computed_field
    @property
    def risk_display(self) -> str:
        return format_risk(self.risk, self.simulated)


class RunInfo(BaseModel):
    as_of: date
    n_runs: int
    seed: int
    label: str = SIMULATED
    assumptions: list[str]
    data_anomalies: list[DataAnomaly]
    observed_samples: dict[str, int]   # step -> number of observed durations
    thin_steps: list[str] = []         # steps with fewer than 5 observed durations
    settings: ORSettings               # resolved (calendars explicit)


class StepDurationSamples(BaseModel):
    step: str
    days: list[int]                    # observed durations, ascending


class ObservedStepDurations(BaseModel):
    steps: list[StepDurationSamples]   # one per transition, in step order, empty lists kept
    anomalies: list[DataAnomaly]       # negative durations, excluded from the samples
    thin_threshold: int                # fewer samples than this: the step is thin


ForecastSkip = Literal["not_open", "expired", "missing_dates", "out_of_order", "inconsistent",
                       "simulation_error"]
MAX_FORECAST_LOTS = 1000   # most distinct lot ids one completion_forecast call accepts


class GroupForecast(BaseModel):
    key: str
    lots: int                                   # ids received for the group
    forecast_lots: int
    not_forecast: dict[ForecastSkip, int]       # zero counts omitted
    p10: date | None
    p50: date | None
    p90: date | None                            # all None when forecast_lots == 0
    thin_steps: list[str]                       # STEPS order
    simulated: bool                             # == bool(thin_steps)
    label: str | None                           # SIMULATED when simulated, else None
    flags: list[str]                            # sorted union of SimResult.flags


class CompletionForecast(BaseModel):
    as_of: date
    n_runs: int
    seed: int
    thin_threshold: int
    observed_samples: dict[str, int]            # step -> sample count
    groups: list[GroupForecast]                 # input order


class LotRiskFailure(BaseModel):
    lot_id: str
    error: str                         # exception class name only ("not_found" for an unknown id)


class LotRiskBatch(BaseModel):
    risks: list[LotRisk]
    failed: list[LotRiskFailure]
    run_info: RunInfo


class LotRiskStep(BaseModel):
    lot_id: str
    risk: LotRisk
    critical_path: CriticalPathResult | None   # None when the lot is not open, has no step date, or its path failed
    path_error: str | None = None      # exception class name when the critical path failed; the risk is kept, the step is unknown


class LotRiskStepBatch(BaseModel):
    lots: list[LotRiskStep]            # in the order asked
    failed: list[LotRiskFailure]
    run_info: RunInfo


class TenderRisk(BaseModel):
    n: int
    risk: float | None                 # max over open lots
    lots: list[LotRisk]
    critical_paths: list[CriticalPathResult]
    run: RunInfo

    @computed_field
    @property
    def risk_display(self) -> str:
        """Display of the riskiest lot (a fact wins over a simulation at equal risk)."""
        scored = [x for x in self.lots if x.risk is not None]
        if not scored:
            return format_risk(None, False)
        return max(scored, key=lambda x: (x.risk, not x.simulated)).risk_display


class ScheduleRequest(BaseModel):
    settings: ORSettings = ORSettings()
    lot_ids: list[str] | None = None   # None = every lot still waiting for commission or board
    as_of: date | None = None          # the facts date; None = the platform's facts date (Africa/Tunis)


class Assignment(BaseModel):
    lot_id: str
    n: int
    j120: date
    needs_commission: bool
    release_date: date                 # earliest session date it can go to (projected)
    commission_session: date | None
    board_session: date | None
    projected_signature: date | None
    expired: bool
    waiting_days: int | None           # board session - earliest feasible board session
    weight_kdt: int
    weight_source: str
    flags: list[str] = []


class SessionLoad(BaseModel):
    kind: Literal["commission", "board"]
    date: date
    capacity: int
    used: int


CURRENT_PRACTICE_RULE = ("Premier arrivé, premier servi : chaque lot prend la première séance de commission "
                         "puis de CA qui a de la place, dans l'ordre où il est prêt (hypothèse de pratique actuelle).")


class CurrentPractice(BaseModel):
    """The same lots, calendars and capacities planned the way they are today: first come, first served (#75)."""
    rule: str = CURRENT_PRACTICE_RULE
    assignments: list[Assignment]
    expired_count: int
    expired_weight_kdt: int
    total_weighted_waiting: int
    session_load: list[SessionLoad]
    saved_by_optimisation: list[str]   # expired with the current practice, on time in the optimised plan
    lost_by_optimisation: list[str]    # the reverse (a heavier lot saved instead); usually empty
    label: str = SIMULATED


class ScheduleResult(BaseModel):
    solver_status: str
    assignments: list[Assignment]
    expired_count: int
    expired_weight_kdt: int
    total_weighted_waiting: int
    already_expired: list[str]         # lots past J120 before any session
    missing_dates: list[str] = []      # lots left out: no J120 or no step date
    session_load: list[SessionLoad]
    label: str = SIMULATED
    run: RunInfo
    current_practice: CurrentPractice | None = None   # the comparison plan (#75)


class WhatIfRequest(BaseModel):
    base: ORSettings = ORSettings()
    changes: ORSettingsChanges = ORSettingsChanges()
    risk_threshold: float = Field(0.5, gt=0, le=1)


class LotDelta(BaseModel):
    lot_id: str
    n: int
    old_risk: float | None
    new_risk: float | None
    delta: float | None
    saved: bool                        # old >= threshold and new < threshold
    old_simulated: bool = True
    new_simulated: bool = True
    flags: list[str] = []              # why the risk could not be computed (missing_j120, missing_step_dates)

    @computed_field
    @property
    def old_display(self) -> str:
        return format_risk(self.old_risk, self.old_simulated)

    @computed_field
    @property
    def new_display(self) -> str:
        return format_risk(self.new_risk, self.new_simulated)


class WhatIfResult(BaseModel):
    as_of: date
    label: str = SIMULATED
    risk_threshold: float
    lots: list[LotDelta]
    expected_expirations_old: float    # sum of probabilities (lots still open)
    expected_expirations_new: float
    saved_by_risk: list[str]
    saved_by_schedule: list[str]       # expired in old schedule, on time in new
    old_schedule: ScheduleResult
    new_schedule: ScheduleResult


# ---- backtest: what Rassed would have said on a past day vs what happened ----
Outcome = Literal["on_time", "expired", "unsuccessful", "open", "unknown"]  # unknown: no J120 to judge by


class BacktestRow(BaseModel):
    lot_id: str
    n: int
    status_at_as_of: str
    j120: date | None
    predicted_risk: float | None
    predicted_simulated: bool
    predicted_signature_p50: date | None
    outcome: Outcome                   # known on truth_date
    outcome_basis: str                 # French, e.g. "non signé au 2026-11-27, J120 le 2026-09-17 dépassé"
    flags: list[str] = []

    @computed_field
    @property
    def risk_display(self) -> str:
        return format_risk(self.predicted_risk, self.predicted_simulated)


class Confusion(BaseModel):
    threshold: float = 0.5
    warned_expired: int = 0            # risk >= threshold and the offers expired
    warned_on_time: int = 0            # false alarm
    missed_expired: int = 0            # risk < threshold but the offers expired
    quiet_on_time: int = 0


class BacktestResult(BaseModel):
    as_of: date
    truth_date: date
    rows: list[BacktestRow]
    brier_score: float | None          # mean (risk - expired)^2 over on_time / expired rows
    confusion: Confusion
    not_open: list[str]                # requested lots that were not open on as_of
    label: str = SIMULATED
    run: RunInfo


# ---- "what would save this tender": smallest set of actions under the threshold ----
Lever = Literal["sign_within", "report_by", "commission_session", "board_session"]
LEVER_EFFORT: dict[str, int] = {"sign_within": 1, "report_by": 2, "commission_session": 3, "board_session": 4}
SaveStatus = Literal["already_safe", "saved", "cannot_save", "expired", "not_open", "missing_dates"]


class SaveAction(BaseModel):
    lever: Lever
    on: date | None = None             # report_by, commission_session, board_session
    days: int | None = None            # sign_within: days after the board
    description: str                   # French


class SaveOption(BaseModel):
    actions: list[SaveAction]
    effort: int                        # sum of LEVER_EFFORT
    risk: float                        # confirmed with settings.n_runs draws
    signature_p50: date | None = None

    @computed_field
    @property
    def risk_display(self) -> str:
        return format_risk(self.risk, True)


AlternativeKey = Literal["extend_offer_validity", "relaunch_consultation"]


class SaveResult(BaseModel):
    lot_id: str
    n: int
    status: SaveStatus
    threshold: float
    current_risk: float | None
    current_simulated: bool
    options: list[SaveOption] = []     # saved: up to 3; cannot_save: the best attempt
    alternatives: list[str] = []       # French recommendations when nothing in the model saves the lot
    alternative_keys: list[AlternativeKey] = []   # stable keys, same order as `alternatives`
    alternatives_kind: Literal["recommendation"] = "recommendation"
    alternatives_status: Literal["to_confirm"] = "to_confirm"
    evaluated_scenarios: int = 0
    label: str = SIMULATED
    assumptions: list[str] = []
    flags: list[str] = []              # why the lot was not assessed (missing_j120, missing_step_dates)

    @computed_field
    @property
    def current_display(self) -> str:
        return format_risk(self.current_risk, self.current_simulated)


class ProposalReason(BaseModel):
    """One explained line of a proposal: template text filled with solver figures, never by a model."""
    item_id: str | None = None
    code: str                      # stable code: "capacity_saturated", "rule_to_confirm", ...
    text: str


class ProposalMeta(BaseModel):
    """Shared base of the proposals: labelled simulé, explained, decided by a person (BF18)."""
    label: str = SIMULATED
    proposal_rule: str             # decision rule applied, in French
    explanation: list[ProposalReason]
    assumptions: list[str]
    flags: list[str] = []
    requires_human_decision: bool = True


class MonthCapacity(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")   # "YYYY-MM"
    seats: int = Field(ge=0)


class PlanScheduleRequest(BaseModel):
    as_of: date
    capacity: list[MonthCapacity] = Field(min_length=1)   # mandatory: AFI provided no capacity
    max_delay_months: int = Field(6, ge=0, le=24)
    item_ids: list[str] | None = None                     # None = the whole plan
    seed: int = 42
    solver_time_limit_s: float = Field(10.0, gt=0)

    @model_validator(mode="after")
    def _unique_months(self) -> "PlanScheduleRequest":
        months = [c.month for c in self.capacity]
        if len(set(months)) != len(months):
            raise ValueError("capacity months must be unique")
        return self


class PlanSlot(BaseModel):
    item_id: str
    n: int
    kind: Literal["tender", "consultation"]
    planned_month: str | None
    scheduled_month: str | None
    delay_months: int | None       # calendar months after the planned month
    cost_kdt: float | None
    flags: list[str] = []


class MonthLoad(BaseModel):
    month: str
    capacity: int
    used: int


class PlanScheduleResult(ProposalMeta):
    solver_status: str
    slots: list[PlanSlot]          # in plan order
    unscheduled: list[str]
    month_load: list[MonthLoad]
    delayed_count: int
    total_delay_months: int


class WorkItem(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    effort_days: int = Field(ge=1)
    due: date | None = None


class Person(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    capacity_days: int = Field(ge=0)


class AssignmentRequest(BaseModel):
    items: list[WorkItem] = Field(min_length=1)
    people: list[Person] = Field(min_length=1)
    seed: int = 42
    solver_time_limit_s: float = Field(10.0, gt=0)

    @model_validator(mode="after")
    def _unique_ids(self) -> "AssignmentRequest":
        if len({i.id for i in self.items}) != len(self.items):
            raise ValueError("item ids must be unique")
        if len({p.id for p in self.people}) != len(self.people):
            raise ValueError("person ids must be unique")
        return self


class WorkAssignment(BaseModel):
    item_id: str
    person_id: str | None
    effort_days: int
    flags: list[str] = []


class PersonLoad(BaseModel):
    person_id: str
    capacity_days: int
    load_days: int
    utilisation: float             # load / capacity, 0.0 when capacity is 0


class AssignmentResult(ProposalMeta):
    solver_status: str
    assignments: list[WorkAssignment]
    loads: list[PersonLoad]
    unassigned: list[str]
    makespan_days: int | None


class PaymentToSchedule(BaseModel):
    statement_id: str
    amount_tnd: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    submitted_on: date             # reception / regularisation date of the file
    special_case: bool = False     # special case of article 103 (45 days)


class PaymentScheduleRequest(BaseModel):
    as_of: date
    statements: list[PaymentToSchedule] | None = None
    contract_ref: str | None = None    # when statements is None: the unpaid statements of this contract

    @model_validator(mode="after")
    def _one_source(self) -> "PaymentScheduleRequest":
        if (self.statements is None) == (self.contract_ref is None):
            raise ValueError("give either statements or contract_ref, not both and not neither")
        return self


class PaymentStep(BaseModel):
    rule_id: str                   # "payment_order" / "payment_by_accountant"
    source: str                    # "Art. 103"
    kind: RuleKind
    status: RuleStatus             # to_confirm is passed on as the catalogue gives it
    trigger: date
    days: int | None
    due: date | None
    formula: str
    flags: list[str] = []


class ScheduledPayment(BaseModel):
    statement_id: str
    amount_tnd: Decimal
    submitted_on: date
    order_due: date | None
    payment_due: date | None
    proposed_payment_on: date | None   # = payment_due: the last legal day
    days_left: int | None              # payment_due - as_of, negative when late
    steps: list[PaymentStep]
    flags: list[str] = []


class PaymentScheduleResult(ProposalMeta):
    as_of: date
    payments: list[ScheduledPayment]
    total_tnd: Decimal
    overdue_count: int


def _check_threshold(threshold: float) -> None:
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0, 1]")


# ---- public functions (data from proc_contracts, date from kernel settings) ----
def save_tender(n: int, threshold: float = 0.5, settings: ORSettings | None = None) -> list[SaveResult]:
    """One result per lot of tender n (empty list if unknown). Proposals only (BF18)."""
    _check_threshold(threshold)
    from modules.proc_or import service
    return service.save_tender(n, threshold, settings or ORSettings())


def save_all(threshold: float = 0.5, settings: ORSettings | None = None, *,
             as_of: date | None = None) -> list[SaveResult]:
    """Every open lot whose risk is at or above the threshold (expired lots included), read at `as_of`
    (None = the platform's facts date)."""
    _check_threshold(threshold)
    from modules.proc_or import service
    return service.save_all(threshold, settings or ORSettings(), as_of=as_of)


def backtest(ns: list[int], as_of: date, truth_date: date | None = None,
             settings: ORSettings | None = None) -> BacktestResult:
    """Replay tenders `ns` as known on `as_of` (no look-ahead) and compare with the outcome known
    on `truth_date` (default today). Raises ValueError if as_of is after truth_date."""
    from modules.proc_or import backtest as bt
    return bt.backtest(ns, as_of, truth_date, settings or ORSettings())


def tender_risk(n: int, settings: ORSettings | None = None) -> TenderRisk | None:
    from modules.proc_or import service
    return service.tender_risk(n, settings or ORSettings())


def open_lot_risks(settings: ORSettings | None = None) -> tuple[list[LotRisk], RunInfo]:
    from modules.proc_or import service
    return service.open_lot_risks(settings or ORSettings())


def observed_step_durations(lots: list[TenderLot], as_of: date | None = None) -> ObservedStepDurations:
    from modules.proc_or import service
    return service.observed_step_durations(lots, as_of)


def completion_forecast(groups: dict[str, list[str]], lots: list[TenderLot], as_of: date | None = None,
                        settings: ORSettings | None = None) -> CompletionForecast:
    """Per group, P10/P50/P90 of the day its last open lot is signed (latest signature per run).
    Lots that cannot be forecast are counted by reason, never guessed. Unknown or repeated ids, or more
    than MAX_FORECAST_LOTS distinct ids: ValueError."""
    from modules.proc_or import forecast
    return forecast.completion_forecast(groups, lots, as_of, settings)


def lot_risks_for(lot_ids: list[str], settings: ORSettings | None = None, lots: list[TenderLot] | None = None,
                  as_of: date | None = None) -> LotRiskBatch:
    """Risk of the requested lots, in the given order; a lot that fails is reported, not raised.
    `lots` is the whole portfolio (duration samples come from it); None reads the repository."""
    from modules.proc_or import service
    return service.lot_risks_for(lot_ids, settings or ORSettings(), lots, as_of)


def lot_risks_and_steps(lot_ids: list[str], settings: ORSettings | None = None,
                        lots: list[TenderLot] | None = None, as_of: date | None = None) -> LotRiskStepBatch:
    """Risk and critical path of the requested lots, in the given order, in one context per call.
    At most MAX_LOTS_PER_CALL distinct ids (more, or a repeated id: ValueError); a lot whose risk fails
    is reported in `failed`; a lot whose critical path fails keeps its risk, with `path_error` set and no
    path. `lots` is the whole portfolio (duration samples come from it); None reads
    the repository."""
    from modules.proc_or import service
    return service.lot_risks_and_steps(lot_ids, settings or ORSettings(), lots, as_of)


def lot_sort_key(lot_id: str) -> tuple[int, int]:
    """Numeric lot id: ("2.9") sorts before ("2.10")."""
    return critical_rule.lot_sort_key(lot_id)


def is_critical(risk: LotRisk, threshold: float = CRITICAL_THRESHOLD) -> bool:
    """A known risk at or above the threshold, or offers already expired (whatever the risk)."""
    return critical_rule.is_critical(risk, threshold)


def rank_critical(risks: Sequence[LotRisk], threshold: float = CRITICAL_THRESHOLD) -> list[LotRisk]:
    """Critical lots only, ordered as the synthesis and the briefing show them: risk descending, days left
    ascending (unknown last), lot id read numerically."""
    return critical_rule.rank_critical(risks, threshold)


def blocking_step(risk: LotRisk, path: CriticalPathResult | None) -> str | None:
    """The step still blocking the lot: the path's remaining bottleneck, else the lot's current step."""
    if path is not None and path.remaining_bottleneck_step:
        return path.remaining_bottleneck_step
    return risk.current_step or None


def blocking_step_of(entry: LotRiskStep) -> str | None:
    """Blocking step of a batch entry; a lot whose critical path failed has no known step."""
    if entry.path_error:
        return None
    return blocking_step(entry.risk, entry.critical_path)


def schedule(request: ScheduleRequest) -> ScheduleResult:
    from modules.proc_or import service
    return service.schedule(request)


def plan_schedule(request: PlanScheduleRequest, items: list[PlanItem] | None = None) -> PlanScheduleResult:
    from modules.proc_or import service
    return service.plan_schedule(request, items)


def assign_work(request: AssignmentRequest) -> AssignmentResult:
    from modules.proc_or import service
    return service.assign_work(request)


def payment_schedule(request: PaymentScheduleRequest) -> PaymentScheduleResult:
    """Raises ValueError when `contract_ref` is unknown."""
    from modules.proc_or import payment_schedule as impl
    return impl.schedule_payments(request)


def what_if(request: WhatIfRequest) -> WhatIfResult:
    from modules.proc_or import service
    return service.what_if(request)


def health() -> ModuleHealth:
    import ortools
    return ModuleHealth(module="proc_or", status="ok", db_schema=SCHEMA,
                        details={"solver": f"OR-Tools CP-SAT {ortools.__version__}", "n_runs_default": 10_000})
