"""proc_execution: contract execution and late penalties end to end (#57, #58), on labelled sample data.

AFI has provided no execution data, so the contracts come from `sample_contracts.yaml`, invented by the team and
labelled « simulé » everywhere. A person records the actual delivery date (confirmed, BF18); the penalty is computed by
proc_rules (amount × daily rate × days late, capped at 5 %); the penalty letter is prepared as a draft in the trust
gate (proc_drafts) and waits for a human validation. Rassed applies, sends and deducts nothing.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from kernel.health import ModuleHealth
from modules.proc_rules.contract import Suspension

SCHEMA = "proc_execution"  # PostgreSQL schema owned by this module

SAMPLE_LABEL = "simulé"
MAX_NOTE_LENGTH = 2000

PenaltyState = Literal["on_time", "in_progress", "late_ongoing", "late_delivered"]
STATE_FR: dict[str, str] = {"on_time": "à temps", "in_progress": "en cours, dans les délais",
                            "late_ongoing": "en retard, non livré", "late_delivered": "livré en retard"}

# who may record a delivery date: the buyer and the technical service that receives the work
RECORDER_ROLES = frozenset({"procurement_officer", "technical"})


class Payment(BaseModel):
    """A payment to the holder (advance, interim or final statement), excluding VAT. Sample data only (« simulé »)."""
    paid_on: date
    amount_excl_vat: Decimal = Field(gt=0)
    label: str = SAMPLE_LABEL


class ExecutionContract(BaseModel):
    ref: str
    tender_label: str
    subject: str
    amount_excl_vat: Decimal
    daily_rate: str                       # e.g. "1/1000", as the contract sets it
    due: date                             # contractual end date
    delivered: date | None = None         # actual delivery: recorded by a person, else the sample's value
    delivered_source: Literal["sample", "recorded"] | None = None
    suspension_days: int = Field(0, ge=0)
    start: date | None = None             # service order: the contractual duration runs from it to `due`
    physical_progress: Decimal | None = Field(None, ge=0, le=100)  # reported by the technical service, %
    suspensions: list[Suspension] = []    # dated stop orders, counted by proc_rules when validated
    payments: list[Payment] = []          # sample payments, oldest first
    sample: bool = True
    label: str = SAMPLE_LABEL

    def paid(self, as_of: date) -> Decimal:
        """Total paid on or before `as_of` (a payment dated later is not counted yet)."""
        return sum((p.amount_excl_vat for p in self.payments if p.paid_on <= as_of), Decimal("0"))


class PenaltyLine(BaseModel):
    contract: ExecutionContract
    as_of: date
    state: PenaltyState
    state_label: str                      # French
    days_late: int
    penalty: Decimal                      # capped, TND
    uncapped: Decimal
    cap: Decimal                          # 5 % of the amount
    capped: bool
    paid: Decimal = Decimal("0")          # paid to the holder up to as_of (sample payments)
    remaining_to_pay: Decimal = Decimal("0")  # amount − paid: what the penalty can still be withheld from
    beyond_remaining: Decimal = Decimal("0")  # part of the penalty above the remaining payments
    formula: str                          # French, with the figures
    rule_id: str
    source: str
    label: str = SAMPLE_LABEL
    flags: list[str] = []


class Exposure(BaseModel):
    """Current penalty exposure: the sum of the penalties as of a day."""
    as_of: date
    total: Decimal
    by_state: dict[str, Decimal]
    paid: Decimal = Decimal("0")
    remaining_to_pay: Decimal = Decimal("0")
    beyond_remaining: Decimal = Decimal("0")  # penalties that the remaining payments cannot cover
    late_contracts: int
    capped_contracts: int
    contracts: int
    label: str = SAMPLE_LABEL


class Delivery(BaseModel):
    id: int | None = None
    contract_ref: str
    delivered: date
    recorded_by: str                      # identity user id
    recorded_by_name: str
    recorded_at: datetime
    note: str | None = None


# ---- execution analysis: progress versus time consumed (#159) ------------------------------------------------------
ExecutionStatus = Literal["on_track", "watch", "significant_delay", "critical"]
STATUS_LABEL_FR: dict[str, str] = {"on_track": "dans les temps", "watch": "à surveiller",
                                   "significant_delay": "retard significatif", "critical": "critique"}
# Internal thresholds (« interne », à valider par l'AFI), never legal. gap = time consumed − progress, in points,
# compared on exact values: on track if progress ≥ time; watch if gap ≤ 10; significant delay if gap ≤ 25;
# critical above 25, or with no progress while time has run.
WATCH_MAX_GAP = Decimal("10")
SIGNIFICANT_MAX_GAP = Decimal("25")
# Payment signal (interne): financial − physical progress beyond this many points is an over- or under-payment.
PAYMENT_GAP_TOLERANCE = Decimal("5")
THRESHOLD_KIND = "interne"
THRESHOLD_NOTE = "Seuils internes, à valider par l'AFI : ils ne sont pas une règle légale."

PaymentSignal = Literal["over_payment", "under_payment", "aligned"]
RecommendationCode = Literal["follow_up", "site_meeting", "check_suspensions", "recovery_schedule",
                             "formal_notice", "check_payments", "record_delivery", "penalty_letter", "close_out"]


class AnalysisInput(BaseModel):
    """Figures for an analysis: percentages typed by a person, or dates. Every figure is a number, never text."""
    physical_progress: Decimal
    financial_progress: Decimal | None = None
    time_consumed: Decimal | None = None          # %, used when no dates are given
    start: date | None = None
    duration_days: int | None = Field(None, gt=0)  # contractual duration, calendar days
    as_of: date | None = None
    suspensions: list[Suspension] = []
    amount_excl_vat: Decimal | None = Field(None, gt=0)
    daily_rate: str | None = None


class Recommendation(BaseModel):
    code: RecommendationCode
    text: str                                     # French; the screen translates by code
    label: Literal["recommandation"] = "recommandation"


class PenaltyExposure(BaseModel):
    """Penalty for the projected delay, through the capped rule of proc_rules (5 %). None when not computable."""
    days: int | None
    penalty: Decimal | None = None
    uncapped: Decimal | None = None
    cap: Decimal | None = None
    capped: bool | None = None
    formula: str | None = None
    rule_id: str = "late_penalty"
    missing: list[str] = []                       # French names of the missing inputs
    message: str


class ExecutionAnalysis(BaseModel):
    contract_ref: str | None = None
    as_of: date | None = None
    physical_progress: Decimal
    financial_progress: Decimal | None
    time_consumed: Decimal                         # %, rounded to 0.1 for display (status uses exact values)
    time_source: Literal["typed", "dates"]
    gap_points: Decimal                            # time − progress
    progress_index: Decimal | None                 # progress ÷ time, 2 decimals
    projected_total_pct: Decimal | None            # time ÷ progress × 100: % of the contractual duration
    projected_overrun_pct: Decimal | None
    contractual_duration_days: int | None
    contractual_end: date | None
    projected_duration_days: Decimal | None
    projected_end: date | None
    projected_delay_days: int | None               # whole days, rounded down: no penalty day is invented
    contractual_late: bool                         # time consumed ≥ 100 % and progress < 100 %
    days_past_end: int | None
    suspended_days: int = 0
    exposure: PenaltyExposure
    financial_gap_points: Decimal | None           # financial − physical progress
    payment_signal: PaymentSignal | None
    status: ExecutionStatus
    status_label: str
    status_rule: str                               # French, the threshold that applied
    threshold_kind: str = THRESHOLD_KIND
    threshold_note: str = THRESHOLD_NOTE
    recommendations: list[Recommendation]
    messages: list[str] = []                       # French, e.g. why no index
    label: str | None = None                       # « simulé » on sample data
    flags: list[str] = []


class AnalysisRejected(Exception):
    """An input is missing or out of range; the French message is a question back to the person."""


class ExecutionError(Exception):
    """French messages, no field value."""


class ContractNotFound(ExecutionError):
    pass


class DeliveryRejected(ExecutionError):
    pass


def list_contracts() -> list[ExecutionContract]:
    """The sample contracts, with the latest recorded delivery date when a person recorded one."""
    from modules.proc_execution import service
    return service.list_contracts()


def penalty_lines(as_of: date | None = None) -> list[PenaltyLine]:
    """One line per contract: state, days late, capped penalty, formula. Most exposed first."""
    from modules.proc_execution import service
    return service.penalty_lines(as_of)


def penalty_line(ref: str, as_of: date | None = None) -> PenaltyLine:
    from modules.proc_execution import service
    return service.penalty_line(ref, as_of)


def exposure(as_of: date | None = None) -> Exposure:
    from modules.proc_execution import service
    return service.exposure(as_of)


def record_delivery(ref: str, delivered: date, *, user_id: str, user_name: str, confirmed: bool,
                    note: str | None = None, as_of: date | None = None) -> Delivery:
    """A person records the actual delivery date; `confirmed` must be true (BF18)."""
    from modules.proc_execution import service
    return service.record_delivery(ref, delivered, user_id=user_id, user_name=user_name, confirmed=confirmed,
                                   note=note, as_of=as_of)


def deliveries(ref: str) -> list[Delivery]:
    from modules.proc_execution import service
    return service.deliveries(ref)


def penalty_letter(ref: str, *, created_by: str, as_of: date | None = None):
    """Prepare the penalty letter as a draft in the trust gate; returns the proc_drafts Draft."""
    from modules.proc_execution import service
    return service.penalty_letter(ref, created_by=created_by, as_of=as_of)


def analyse(data: AnalysisInput) -> ExecutionAnalysis:
    """Progress versus time consumed, computed by code only (#159). Raises AnalysisRejected with a question."""
    from modules.proc_execution import analysis
    return analysis.analyse(data)


def analyse_contract(ref: str, as_of: date | None = None) -> ExecutionAnalysis:
    """The analysis of a sample contract from its dates, suspensions, reported progress and payments (« simulé »)."""
    from modules.proc_execution import analysis
    return analysis.analyse_contract(ref, as_of)


def health() -> ModuleHealth:
    from modules.proc_execution import service
    return service.health()
