"""insights: Dashboard views (Rassed first): expiry watchlist, portfolio, bottlenecks, plan vs reality.

Numbers come from proc_contracts / proc_or contracts, never from a model.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from kernel.events import Event
from kernel.health import ModuleHealth
from modules.audit.contract import ActorKind
from modules.dalila_conversation.contract import INSIGHT_EVENTS, Step
from modules.identity.contract import Role

SCHEMA = 'insights'  # PostgreSQL schema owned by this module
PLANNED: list[str] = []


HeadingKey = Literal[
    "timeline.empty", "timeline.onlyUndated", "timeline.expired", "timeline.atRisk", "timeline.allWithin",
    "timeline.noneExpired",
    "signed.empty", "signed.noTrackedLots", "signed.noSignatureDates", "signed.progress",
    "durations.empty", "durations.allThin", "durations.slowest",
    "planGap.empty", "planGap.late", "planGap.noneLate",
    "watchlist.empty", "watchlist.onlyUndated", "watchlist.count",
    "committeeLoad.empty", "committeeLoad.full", "committeeLoad.room",
    "penalties.empty", "penalties.capped", "penalties.uncapped",
    "budget.empty", "budget.progress",
    "zones.empty", "zones.progress",
]
RiskStatus = Literal["computed", "expired", "simulation_failed", "restricted"]
RiskAccess = Literal["full", "restricted"]
WatchBand = Literal["safe", "watch", "critical", "expired", "unknown"]
MilestoneKey = Literal["j60", "j120_minus_45", "j90", "j120"]
PlanGapStepKey = Literal["launch", "open_offers", "purchasing_commission", "send_to_markets_commission"]
UNSET = "unset"                 # filter sentinel: the field is empty
# Roles that read simulated risk; kept equal to the access policy of GET /tenders/{n}/risk by a test.
RISK_READERS: frozenset[Role] = frozenset({"procurement_officer", "committee_secretariat", "director_general"})


class DashboardFilters(BaseModel):
    start: str | None = None        # YYYY-MM
    end: str | None = None          # YYYY-MM
    zone: str | None = None         # a value, or "unset"
    procedure: str | None = None
    directorate: str | None = None


class AppliedFilters(DashboardFilters):
    lots_total: int
    lots_selected: int
    undated_excluded: int


class Heading(BaseModel):
    key: HeadingKey
    params: dict[str, int | str] = Field(default_factory=dict)


class FilterOption(BaseModel):
    value: str
    count: int                      # over all lots, before filtering


class FilterOptions(BaseModel):
    zones: list[FilterOption]
    procedures: list[FilterOption]
    directorates: list[FilterOption]


class DateSpan(BaseModel):
    start: date                     # inclusive, start <= end
    end: date


class UndatedLot(BaseModel):
    lot_id: str
    n: int
    lot_index: int | None
    reference: str | None
    status: str
    reason: Literal["missing_dates"] = "missing_dates"


class Summary(BaseModel):
    lots: int
    in_progress: int
    under_evaluation: int
    alerts: int
    urgent: int
    j120_expired: int
    missing_dates: int
    risk_not_computed: int | None   # None when the reader is restricted


class Band(BaseModel):
    p10: date
    p50: date
    p90: date
    before_j120: DateSpan | None
    after_j120: DateSpan | None
    label: Literal["simulé"] = "simulé"


class TimelineRow(BaseModel):
    lot_id: str
    n: int
    lot_index: int | None
    reference: str | None
    status: str
    opening: date
    j120: date
    days_left: int
    expired: bool
    overrun_days: int
    risk_status: RiskStatus
    band: Band | None
    risk: float | None
    risk_display: str | None


class OfferTimeline(BaseModel):
    rows: list[TimelineRow]
    undated: list[UndatedLot]
    today: date
    domain_start: date | None
    domain_end: date | None
    heading: Heading


class MonthPoint(BaseModel):
    month: str
    planned: int
    approved: int
    signed: int
    planned_cum: int
    approved_cum: int
    signed_cum: int


class SignedSeries(BaseModel):
    months: list[MonthPoint]
    reference_month: str
    consultations_excluded: int
    plan_lines_without_month: int
    plan_lines_unlinked_excluded: int
    plan_lines_without_publish_month: int
    approved_without_signature: int
    heading: Heading


class StepDuration(BaseModel):
    step: str
    cases: int
    thin: bool
    values: list[int]
    median: int | None
    p25: int | None
    p75: int | None
    min: int | None
    max: int | None


class DurationAnomaly(BaseModel):
    n: int
    step: str
    days: int


class StepDurations(BaseModel):
    steps: list[StepDuration]
    anomalies: list[DurationAnomaly]
    thin_threshold: int
    heading: Heading


class PlanGapRow(BaseModel):
    n: int
    planned_month: str | None
    actual_month: str | None
    months_late: int | None
    reason: Literal["no_planned_month", "not_started"] | None   # a row with a reason has no bar


class PlanGapStep(BaseModel):
    step: PlanGapStepKey
    source: Literal["tracking", "plan_link"]
    rows: list[PlanGapRow]
    missing_planned: int
    missing_actual: int
    overdue_not_started: int
    heading: Heading


class PlanGaps(BaseModel):
    default_step: Literal["launch"] = "launch"
    steps: list[PlanGapStep]


class DialMark(BaseModel):
    key: MilestoneKey
    date: date | None
    fraction: float | None          # both None when the lot's checkpoint is missing


class WatchRow(BaseModel):
    lot_id: str
    n: int
    lot_index: int | None
    reference: str | None
    status: str
    opening: date
    j120: date
    days_left: int
    overrun_days: int
    elapsed_days: int
    window_days: int
    dial_fraction: float
    band: WatchBand
    milestones: list[DialMark]
    next_milestone: DialMark | None
    risk_status: RiskStatus
    risk: float | None
    risk_display: str | None
    risk_label: str | None
    blocking_step: str | None = None    # proc_or step code blocking the lot; None unless risk_status == "computed"


class Watchlist(BaseModel):
    rows: list[WatchRow]
    undated: list[UndatedLot]
    total: int
    shown: int
    heading: Heading


class SimulationSnapshot(BaseModel):
    label: Literal["simulé"] = "simulé"
    as_of: date
    seed: int
    n_runs: int
    thin_steps: list[str]
    lots_simulated: int


class RassedDashboard(BaseModel):
    as_of: date
    risk_access: RiskAccess
    filters: AppliedFilters
    options: FilterOptions
    summary: Summary
    timeline: OfferTimeline
    signed: SignedSeries
    durations: StepDurations
    plan_gaps: PlanGaps
    watchlist: Watchlist
    simulation: SimulationSnapshot | None   # None when restricted


# ---- phase 2 charts (#77): sample data and simulations ---------------------------------------------------------
ChartBasis = Literal["sample", "simulated", "tracking"]
LoadPlan = Literal["optimised", "current_practice"]


class CommitteeLoadPoint(BaseModel):
    kind: Literal["commission", "board"]
    date: date
    used: int
    capacity: int
    full: bool                       # used >= capacity (capacity 0 counts as full)


class CommitteeLoad(BaseModel):
    optimised: list[CommitteeLoadPoint]          # sorted by (date, kind)
    current_practice: list[CommitteeLoadPoint]   # [] when the solve gave no comparison
    full_sessions: int                           # in `optimised`
    basis: ChartBasis = "simulated"
    label: Literal["simulé"] = "simulé"
    filters_apply: Literal[False] = False
    assumption: str                              # French: the supposed calendar and its capacity
    heading: Heading


class PenaltyBar(BaseModel):
    ref: str
    state: str                                   # PenaltyState
    days_late: int
    penalty_pct: Decimal                         # penalty / contract value x 100, 0.01
    uncapped_pct: Decimal
    cap_pct: Decimal                             # the cap's share, from proc_rules through proc_execution
    capped: bool
    flags: list[str] = []                        # e.g. final_amount_assumed_equal_to_amount


class PenaltyExposureChart(BaseModel):
    as_of: date
    bars: list[PenaltyBar]                       # order of proc_execution.penalty_lines (most exposed first)
    contracts: int                               # == exposure.contracts (every sample contract)
    late_contracts: int                          # == exposure.late_contracts (days_late > 0)
    capped_contracts: int                        # == exposure.capped_contracts
    not_computable: int                          # contracts with a value <= 0: no bar, no division
    basis: ChartBasis = "sample"
    label: Literal["simulé"] = "simulé"
    filters_apply: Literal[False] = False
    heading: Heading


class BudgetPoint(BaseModel):
    month: str                                   # YYYY-MM
    committed_cum: Decimal
    paid_cum: Decimal


class BudgetSeries(BaseModel):
    as_of: date
    points: list[BudgetPoint]                    # first start month .. as_of month, no gaps
    committed_total: Decimal
    paid_total: Decimal
    undated: int                                 # contracts with start=None: not on the curve
    basis: ChartBasis = "sample"
    label: Literal["simulé"] = "simulé"
    filters_apply: Literal[False] = False
    heading: Heading


class ZoneProgress(BaseModel):
    zone: str
    lots: int
    signed: int
    open: int
    expired: int
    unsuccessful: int
    validated: int
    proposed: int                                # location_status counts


class GovernorateProgress(BaseModel):
    governorate: str | None                      # None = zone known, governorate not
    lots: int
    signed: int
    open: int
    expired: int
    unsuccessful: int
    validated: int
    proposed: int
    zones: list[ZoneProgress]                    # sorted by -lots, zone


class ZoneMap(BaseModel):
    as_of: date
    governorates: list[GovernorateProgress]      # sorted by -lots, governorate (None last)
    unlocated: int                               # selected lots with zone None and governorate None
    validated: int                               # lots whose location a person validated
    proposed: int                                # lots whose location code proposed, not yet validated
    applied: AppliedFilters
    basis: ChartBasis = "tracking"
    heading: Heading


class PhaseTwoCharts(BaseModel):
    as_of: date
    committee_load: CommitteeLoad | None         # None when not a risk reader (RISK_READERS), like `simulation`
    committee_load_status: Literal["computed", "restricted", "unavailable"]
    penalties: PenaltyExposureChart
    budget: BudgetSeries
    zones: ZoneMap


MetricId = Literal["late_tenders", "open_tenders", "near_j120_lots", "avg_evaluation_days",
                   "completion_forecast"]
FilterName = Literal["governorate", "zone", "procedure", "step", "period"]
StageStep = Literal["published", "opened", "under_evaluation", "evaluated", "at_commission",
                    "approved_waiting_signature"]
AskStatus = Literal["answered", "no_data", "out_of_scope", "not_understood", "unknown_place", "ambiguous",
                    "unsupported_filter", "restricted"]
ASK_MAX = 500


class GovernorateRef(BaseModel):
    code: int
    fr: str
    ar: str


class MetricInfo(BaseModel):
    id: MetricId
    name_fr: str
    name_ar: str
    definition_fr: str
    definition_ar: str
    unit_fr: str
    unit_ar: str
    filters: list[FilterName]
    risk: bool


class ZoneRef(BaseModel):
    zone: str
    governorate: GovernorateRef | None          # when the lots' governorate text resolves
    governorate_text: str | None                # raw text otherwise (None: lots carry no governorate)


class AskFilters(BaseModel):
    governorate: GovernorateRef | None = None
    zone: ZoneRef | None = None
    procedure: str | None = None
    step: StageStep | None = None
    start: str | None = None                    # YYYY-MM
    end: str | None = None


class ForecastRange(BaseModel):
    lots: int
    forecast_lots: int
    not_forecast: dict[str, int]
    p10: date | None
    p50: date | None
    p90: date | None
    simulated: bool
    label: str | None
    thin_steps: list[str]


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=ASK_MAX)


class AskAnswer(BaseModel):
    status: AskStatus
    as_of: date
    metric: MetricInfo | None = None
    filters: AskFilters = AskFilters()
    value: int | float | None = None
    lots: int | None = None
    forecast: ForecastRange | None = None
    label: str | None = None
    unknown_terms: list[str] = []               # leftover tokens, as written
    candidates: list[str] = []
    available_metrics: list[MetricInfo]         # always, filtered to the reader
    governorates: list[GovernorateRef] = []     # filled on unknown_place and not_understood


class ZoneForecast(BaseModel):
    governorate: str | None                     # the lot text, like ZoneProgress
    zone: str                                   # a value or UNSET
    lots: int                                   # selected lots in the zone, any status
    open_lots: int                              # status in TIMELINE_STATUSES
    forecast: ForecastRange


class ZoneForecasts(BaseModel):
    as_of: date
    risk_access: RiskAccess
    zones: list[ZoneForecast]                   # [] when restricted
    applied: AppliedFilters
    n_runs: int | None
    seed: int | None
    thin_threshold: int | None                  # None when restricted


MIN_SESSIONS = 5                # a breakdown is released only with at least this many distinct sessions
SUMMARY_TZ = "Africa/Tunis"     # a summary day is a calendar day in this zone
CAPTURED_EVENTS: tuple[str, ...] = (
    "proc_contracts.step_recorded",
    "proc_contracts.alert_raised",
    "proc_contracts.alert_acknowledged",
    "proc_contracts.alert_resolved",
    "proc_importers.import_completed",
    *INSIGHT_EVENTS,                    # the coded Dalila conversation events (#36)
)
CaptureOutcome = Literal["stored", "duplicate", "ignored", "rejected"]


class InsightsUnavailable(RuntimeError):
    """The event store cannot be reached; the event must be delivered again."""


class CapturedEvent(BaseModel):
    """The allowlisted projection of a bus event: codes, ids, counts and dates, never free text."""
    event_id: str
    name: str
    module: str
    at: datetime
    target_id: str | None
    session_ref: str | None
    session_key_fp: str | None
    actor_kind: ActorKind
    attrs: dict[str, str | int | bool]


class CaptureStore(Protocol):
    def insert_event(self, captured: CapturedEvent) -> bool:
        """True when stored, False when the event id was already there."""
        ...


class BreakdownRow(BaseModel):
    day: date
    event_name: str
    dimension: str
    value: str
    n_events: int
    n_sessions: int


class SummaryRebuild(BaseModel):
    day_from: date
    day_to: date
    events: int
    groups: int


class DalilaCell(BaseModel):
    """One released cell of the nightly summary: a (day, value) pair judged on its own against MIN_SESSIONS.

    Only released cells exist. A held cell (fewer than MIN_SESSIONS sessions) and an empty one are both absent, so
    the screen cannot tell them apart and shows "not shown" for either, never 0.
    """
    day: date
    value: str
    n_events: int = Field(ge=1)
    n_sessions: int = Field(ge=MIN_SESSIONS)    # one day's distinct sessions; never summed across days


JourneyDimension = Literal["profile", "intent", "stage", "sentiment"]
JOURNEY_DIMENSIONS: tuple[str, ...] = ("profile", "intent", "stage", "sentiment")


class JourneySignalRow(BaseModel):
    """One released cell of the investor journey (#43): sessions of one day whose analysed turns hold this value.

    Judged on its own day against MIN_SESSIONS, never summed across days (a visitor seen on two days would count
    twice). A value is a closed code of `dalila_conversation`, `unknown` included (a choice below the confidence
    threshold). A held or empty cell is absent, never 0."""
    day: date
    dimension: JourneyDimension
    value: str
    n_sessions: int = Field(ge=MIN_SESSIONS)


class DemandSupplyRow(BaseModel):
    zone_code: int
    zone_name_fr: str | None
    zone_name_ar: str | None
    supply_lots: int = Field(ge=0)
    supply_area_m2: int
    supply_area_missing: int = Field(ge=0)
    demand_searches: int | None         # sum of n_events of the released (day, zone) cells; None: none released
    released_days: int = Field(ge=0)    # days with a released cell for this zone


class DemandSupply(BaseModel):
    supply_basis: Literal["all_lots_state_uninterpreted"] = "all_lots_state_uninterpreted"
    rows: list[DemandSupplyRow]


class UnmetDemand(BaseModel):
    daily_total: list[DalilaCell]
    by_zone: list[DalilaCell]
    by_governorate: list[DalilaCell]
    by_area_band: list[DalilaCell]
    by_outcome: list[DalilaCell]


class SectorLabel(BaseModel):
    code: str
    label_fr: str
    label_ar: str


class SectorTrends(BaseModel):
    """Searches per sector code and day. R4: every cell has at least MIN_SESSIONS distinct sessions. R5: a day's cells
    are the whole partition of that day's searches and appear only on a day where nothing is withheld in any other
    Dalila view; otherwise the day has no sector cell. No total and no `all` cell; `n_sessions` is never summed.
    `other` and `not_asked` are reserved codes labelled by the screen; `labels` are the current catalogue's."""
    basis: Literal["sector"] = "sector"
    sector_captured: bool = False
    labels: list[SectorLabel] = []
    cells: list[DalilaCell]


class GovernorateTrends(BaseModel):
    basis: Literal["governorate"] = "governorate"
    cells: list[DalilaCell]


class UnansweredDay(BaseModel):
    day: date
    unanswered: int | None              # sum of the released restate / fallback cells of the day; None: none released
    turns: int | None                   # events of the released "all turns" cell; None: not released
    rate: float | None                  # unanswered / turns, only when both are released


class Unanswered(BaseModel):
    by_outcome: list[DalilaCell]
    days: list[UnansweredDay]


class DalilaDashboard(BaseModel):
    day_from: date
    day_to: date
    min_sessions: int = MIN_SESSIONS
    demand_supply: DemandSupply
    unmet_demand: UnmetDemand
    sector_trends: SectorTrends
    governorate_trends: GovernorateTrends = Field(default_factory=lambda: GovernorateTrends(cells=[]))
    unanswered: Unanswered


# ---- Dalila phase 2 (#40): journey, language, channel, incentives --------------------------------------------
ViewStatus = Literal["ok", "not_collected"]
# closed set of arrival channels; the emitter owns it (`dalila_conversation.contract.Channel`), kept equal by a test
ChannelCode = Literal["web", "widget", "mobile", "unknown"]


class DalilaJourneyStep(BaseModel):
    """One released funnel cell of one day: sessions that reached `step` that day, never added across days.

    `continuation` is the share that went on from the previous step the same day, `n_sessions[step] /
    n_sessions[previous]`; None for the first step and whenever one of the two cells is not released.
    """
    step: Step
    day: date
    n_events: int = Field(ge=1)
    n_sessions: int = Field(ge=MIN_SESSIONS)
    continuation: float | None = None


class DalilaLanguageCell(BaseModel):
    language: Literal["fr", "ar"]
    day: date
    n_events: int = Field(ge=1)
    n_sessions: int = Field(ge=MIN_SESSIONS)


class DalilaChannelCell(BaseModel):
    channel: ChannelCode
    day: date
    n_events: int = Field(ge=1)
    n_sessions: int = Field(ge=MIN_SESSIONS)


class DalilaChannelView(BaseModel):
    status: ViewStatus                 # "not_collected": no event of the window carries the dimension yet
    cells: list[DalilaChannelCell] = Field(default_factory=list)


class DalilaIncentiveView(BaseModel):
    """Incentive awareness is not collected: an empty list, never zeros, until an `incentive_seen` code exists."""
    status: ViewStatus
    cells: list[DalilaCell] = Field(default_factory=list)


class DalilaPhaseTwoPayload(BaseModel):
    day_from: date
    day_to: date
    min_sessions: int = MIN_SESSIONS
    journey: list[DalilaJourneyStep]
    language: list[DalilaLanguageCell]
    channel: DalilaChannelView
    incentives: DalilaIncentiveView


def rassed_dashboard(filters: DashboardFilters, include_risk: bool) -> RassedDashboard:
    """Every series of the Rassed dashboard, from one load of the portfolio (risk simulated at most once)."""
    from modules.insights import service
    return service.rassed_dashboard(filters, include_risk)


def rassed_phase_two(filters: DashboardFilters, include_risk: bool,
                     as_of: date | None = None) -> PhaseTwoCharts:
    """The four phase 2 charts. Filters reach the zone map only. Raises ValueError on bad filters
    (same rules as rassed_dashboard)."""
    from modules.insights import dashboard_phase2
    return dashboard_phase2.rassed_phase_two(filters, include_risk, as_of)


def rassed_forecast(filters: DashboardFilters, include_risk: bool, as_of: date | None = None) -> ZoneForecasts:
    """Per-zone P10/P50/P90 finish dates of the open lots; restricted readers get no simulation."""
    from modules.insights import dashboard_forecast
    return dashboard_forecast.rassed_forecast(filters, include_risk, as_of)


def ask_data(question: str, include_risk: bool, as_of: date | None = None) -> AskAnswer:
    """Answer a French or Arabic question from the fixed metric list; a number only when fully understood."""
    from modules.insights import ask
    return ask.answer(question, include_risk, as_of)


def portfolio_status(filters: DashboardFilters, include_risk: bool = False) -> Summary:
    """The ledger counters over the selected lots."""
    from modules.insights import service
    return service.portfolio_status(filters, include_risk)


def offer_timeline(filters: DashboardFilters, include_risk: bool = False) -> OfferTimeline:
    """One bar per lot from opening to J120, with the simulated signature band."""
    from modules.insights import service
    return service.offer_timeline(filters, include_risk)


def expiry_watchlist(filters: DashboardFilters, include_risk: bool = False) -> Watchlist:
    """Open lots by urgency, with the 120-day dial values."""
    from modules.insights import service
    return service.expiry_watchlist(filters, include_risk)


def signed_plan_vs_reality(filters: DashboardFilters) -> SignedSeries:
    """Planned, approved and signed tenders per month."""
    from modules.insights import service
    return service.signed_plan_vs_reality(filters)


def bottlenecks(filters: DashboardFilters) -> StepDurations:
    """Observed duration per step."""
    from modules.insights import service
    return service.bottlenecks(filters)


def plan_vs_reality(filters: DashboardFilters) -> PlanGaps:
    """Annual plan months against actual months, per tender and step."""
    from modules.insights import service
    return service.plan_vs_reality(filters)


def dalila_dashboard(day_from: date, day_to: date) -> DalilaDashboard:
    """The four Dalila views from the released nightly summaries; a window is at most 366 days (ValueError)."""
    from modules.insights import service
    return service.dalila_dashboard(day_from, day_to)


def investor_journey_signals(day_from: date, day_to: date) -> list[JourneySignalRow]:
    """Profile, intent, stage and sentiment of Dalila visitors per day, from released cells only (at least
    MIN_SESSIONS distinct sessions on that day). The data the investor journey screen (#40) reads; a window is at
    most 366 days (ValueError)."""
    from modules.insights import service
    return service.investor_journey_signals(day_from, day_to)


def dalila_phase_two(day_from: date, day_to: date) -> DalilaPhaseTwoPayload:
    """Journey, language, channel and incentive views from released cells only; a window is at most 366 days."""
    from modules.insights import service
    return service.dalila_phase_two(day_from, day_to)


def resolve_dalila_window(start: date | None, end: date | None, now: datetime | None = None) -> tuple[date, date]:
    """The (start, end) to read: a missing end is yesterday in Tunis, a missing start is 29 days before the end."""
    from modules.insights import service
    return service.resolve_dalila_window(start, end, now)


def capture(event: Event) -> CaptureOutcome:
    """Project a bus event and store it once (keyed on the event id)."""
    from modules.insights import service
    return service.capture(event)


@contextmanager
def capture_store(store: CaptureStore) -> Iterator[CaptureStore]:
    """Install a store for the duration of the block; the previous one is restored on exit."""
    from modules.insights import service
    with service.capture_store(store) as installed:
        yield installed


def rebuild_summaries(day_from: date, day_to: date) -> SummaryRebuild:
    """Rebuild the daily summary for a window of Tunis days, in one transaction."""
    from modules.insights import service
    return service.rebuild_summaries(day_from, day_to)


def rebuild_recent_summaries(days: int = 7, now: datetime | None = None) -> SummaryRebuild:
    """Rebuild the last `days` complete Tunis days, by the wall clock."""
    from modules.insights import service
    return service.rebuild_recent_summaries(days, now)


def breakdowns(day_from: date, day_to: date, event_name: str | None = None) -> list[BreakdownRow]:
    """Summary groups released whole or not at all: a (day, event, dimension) group is returned only when every cell
    (and the residual cell of sessions without a value) holds at least MIN_SESSIONS distinct sessions; otherwise the
    group is omitted entirely (empty). The total (`all`) keeps its own threshold."""
    from modules.insights import service
    return service.breakdowns(day_from, day_to, event_name)


def health() -> ModuleHealth:
    return ModuleHealth(module=__name__.split('.')[1], status="ok", db_schema=SCHEMA,
                        details={"planned": PLANNED})
