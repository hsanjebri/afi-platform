"""proc_execution: contract execution and late penalties end to end (#57, #58), on labelled sample data.

AFI has provided no execution data, so the contracts come from `sample_contracts.yaml`, invented by the team and
labelled « simulé » everywhere. A person records the actual delivery date (confirmed, BF18); the penalty is computed by
proc_rules (amount × daily rate × days late, capped at 5 %); the penalty letter is prepared as a draft in the trust
gate (proc_drafts) and waits for a human validation. Rassed applies, sends and deducts nothing.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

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

# Formal notice (#165), internal rule: a « mise en demeure » may be prepared for a contract not yet delivered whose
# analysis status is one of these, or whose contractual duration is already used up while the work is unfinished.
FORMAL_NOTICE_STATUSES: tuple[ExecutionStatus, ...] = ("significant_delay", "critical")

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


class FormalNoticeEligibility(BaseModel):
    """Whether a formal notice may be prepared from this analysis, and why (internal rule, never legal)."""
    allowed: bool
    recommended: bool                             # the analysis itself lists a formal notice (labelled recommendation)
    reason: str                                   # French; shown to the person when refused
    rule_kind: str = THRESHOLD_KIND


class AnalysisRejected(Exception):
    """An input is missing or out of range; the French message is a question back to the person."""


class ExecutionError(Exception):
    """French messages, no field value."""


class ContractNotFound(ExecutionError):
    pass


class DeliveryRejected(ExecutionError):
    pass


# ---- the seven phases of a contract's life after the award (#68) --------------------------------------------------
# With the offers and committee sessions of proc_contracts these make the nine phases of the specification
# (proc_contracts.contract.SPEC_PHASES). Each phase is an append-only table; a person confirms every record (BF18) and
# every date, amount and sequence check is code. No legal threshold is applied here (articles 101 to 104: R2-02).
ExecutionPhase = Literal["contract", "service_orders", "payment_statements", "amendments",
                         "acceptances", "guarantees", "final_settlement"]
POST_AWARD_PHASES: dict[str, str] = {   # phase -> table
    "contract": "signed_contracts", "service_orders": "service_orders", "payment_statements": "payment_statements",
    "amendments": "amendments", "acceptances": "acceptances", "guarantees": "guarantees",
    "final_settlement": "final_settlements",
}
LOT_ID_PATTERN = r"^\d+(\.\d+)?$"                 # "11" or "11.2", as in proc_contracts
DAILY_RATE_PATTERN = r"^[1-9]\d*/[1-9]\d*$"        # "1/1000": a positive fraction, as proc_rules reads it
MONEY_DIGITS = {"max_digits": 14, "decimal_places": 3}   # TND to the millime: what Numeric(14, 3) stores


class _PhaseBase(BaseModel):
    """What every phase record carries. `recorded_*` are filled in by `record_phase`, never by the caller."""
    id: int | None = None
    contract_ref: str = Field(min_length=1, max_length=64)
    recorded_by: str = ""
    recorded_by_name: str = ""
    recorded_at: datetime | None = None
    note: str | None = Field(None, max_length=MAX_NOTE_LENGTH)


class SignedContract(_PhaseBase):
    """Phase « contract ». The ref is new: it must not shadow a sample contract or an earlier record."""
    phase: Literal["contract"] = "contract"
    lot_id: str | None = Field(None, pattern=LOT_ID_PATTERN)     # the tracked lot it comes from, when known
    signed_on: date
    amount_excl_vat: Decimal = Field(gt=0, **MONEY_DIGITS)
    duration_days: int = Field(gt=0)
    daily_rate: str = Field(pattern=DAILY_RATE_PATTERN)


class ServiceOrder(_PhaseBase):
    """Phase « service_orders »: start, then stop and resume in turn."""
    phase: Literal["service_orders"] = "service_orders"
    kind: Literal["start", "stop", "resume"]
    issued_on: date


class PaymentStatement(_PhaseBase):
    """Phase « payment_statements »: a statement (advance, interim, final) and when it was paid."""
    phase: Literal["payment_statements"] = "payment_statements"
    kind: Literal["advance", "interim", "final"]
    amount_excl_vat: Decimal = Field(gt=0, **MONEY_DIGITS)
    submitted_on: date
    paid_on: date | None = None


class Amendment(_PhaseBase):
    """Phase « amendments ». A change of amount and/or of duration; at least one is not zero."""
    phase: Literal["amendments"] = "amendments"
    signed_on: date
    amount_delta: Decimal = Field(Decimal("0"), **MONEY_DIGITS)
    days_delta: int = 0


class Acceptance(_PhaseBase):
    """Phase « acceptances »: provisional, then final."""
    phase: Literal["acceptances"] = "acceptances"
    kind: Literal["provisional", "final"]
    on: date
    with_reserves: bool = False


class Guarantee(_PhaseBase):
    """Phase « guarantees ». A row without `released_on` issues a guarantee; a row with it releases a kind that was
    issued (its `issued_on` is the date of the issue)."""
    phase: Literal["guarantees"] = "guarantees"
    kind: Literal["provisional", "definitive", "retention", "advance"]
    amount: Decimal = Field(gt=0, **MONEY_DIGITS)
    issued_on: date
    released_on: date | None = None


class FinalSettlement(_PhaseBase):
    """Phase « final_settlement »: the end point. A negative balance means the holder owes AFI."""
    phase: Literal["final_settlement"] = "final_settlement"
    settled_on: date
    balance_excl_vat: Decimal = Field(**MONEY_DIGITS)
    penalties_withheld: Decimal = Field(Decimal("0"), ge=0, **MONEY_DIGITS)


PhaseRecord = Annotated[
    SignedContract | ServiceOrder | PaymentStatement | Amendment | Acceptance | Guarantee | FinalSettlement,
    Field(discriminator="phase")]


class PhaseRejected(ExecutionError):
    """The record breaks a rule (sequence, date, amount...). French message, nothing was written."""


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


def record_phase(record: PhaseRecord, *, user_id: str, user_name: str, confirmed: bool,
                 as_of: date | None = None) -> PhaseRecord:
    """A person records one phase of a contract; `confirmed` must be true (BF18). Every check is code. Raises
    PhaseRejected, ContractNotFound or ValidationError (a malformed figure)."""
    from modules.proc_execution import service
    return service.record_phase(record, user_id=user_id, user_name=user_name, confirmed=confirmed, as_of=as_of)


def phase_history(phase: ExecutionPhase, contract_ref: str) -> list[PhaseRecord]:
    """The records of one phase of one contract, oldest first. Raises ContractNotFound."""
    from modules.proc_execution import service
    return service.phase_history(phase, contract_ref)


def phase_tables() -> dict[str, str]:
    """{phase: "proc_execution.<table>"}, read from the declared tables."""
    from modules.proc_execution.adapters import sql
    return {phase: table.fullname for phase, table in sql._PHASE_TABLES.items()}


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


def formal_notice_eligibility(analysis: ExecutionAnalysis, *, delivered: bool) -> FormalNoticeEligibility:
    """The internal gate for a formal notice: not delivered AND (significant delay, critical, or contractually late)."""
    from modules.proc_execution import formal_notice as notice
    return notice.eligibility(analysis, delivered=delivered)


def formal_notice(ref: str, *, created_by: str, as_of: date | None = None):
    """Prepare the formal notice (« mise en demeure ») as a draft in the trust gate; returns the proc_drafts Draft.
    Raises ContractNotFound (unknown ref), DeliveryRejected (not eligible), AnalysisRejected (no start or progress).
    The draft stays « projet à valider »: nothing is sent, signed or deducted."""
    from modules.proc_execution import formal_notice as builder
    return builder.formal_notice(ref, created_by=created_by, as_of=as_of)


def health() -> ModuleHealth:
    from modules.proc_execution import service
    return service.health()
