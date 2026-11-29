"""proc_contracts public contract: tender lots, annual plan items, life-cycle events, the nine-phase contract
record, alerts."""
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, Any, Literal, Protocol, Union

from pydantic import BaseModel, ConfigDict, Field

from kernel.health import ModuleHealth
from modules.audit.contract import ActorKind
from modules.identity.contract import SessionRef
from modules.proc_rules.contract import IntegrityEvidence

if TYPE_CHECKING:
    from modules.proc_contracts.notify import Notifier

SCHEMA = "proc_contracts"

TenderStatus = Literal[
    "not_launched", "published", "opened", "under_evaluation", "evaluated",
    "at_commission", "approved_waiting_signature", "signed", "unsuccessful",
]

# Life-cycle steps in order (dates on TenderLot)
STEPS = (
    "tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
    "commission_submission", "board_date", "signature_date",
)
# Every date a person can record, in order. Beyond STEPS (the chain proc_or simulates) it holds the
# commission's "complete file received" date, which starts the art. 72 opinion deadline (#69).
EVENT_ORDER = (*STEPS[:5], "commission_file_complete", *STEPS[5:])


class TenderLot(BaseModel):
    id: str                      # "11" or "11.2" (lot index, 1-based)
    n: int                       # tender number in AFI's tracking sheet
    lot_index: int | None = None
    lot: str | None = None       # lot label as written by AFI
    row: int | None = None
    reference: str | None = None
    object: str | None = None
    kind: str | None = None
    nature: str | None = None
    contract_days: int | None = None
    plan_month: datetime | None = None
    tuneps_insertion: datetime | None = None
    opening: datetime | None = None
    sent_for_evaluation: datetime | None = None
    evaluation_report: datetime | None = None
    commission_submission: datetime | None = None
    commission_file_complete: datetime | None = None   # complete file received, validated by a person (#69)
    board_date: datetime | None = None
    signature_date: datetime | None = None
    registration_date: datetime | None = None
    commission_number: str | None = None
    commission_opinion: str | None = None
    board_number: str | None = None
    board_opinion: str | None = None
    awardee: str | None = None
    amount_tnd: float | None = None
    j60: datetime | None = None
    j90: datetime | None = None
    j120: datetime | None = None
    j120_minus_45: datetime | None = None
    evaluation_days: int | None = None      # snapshot at import date
    dg_authorization_needed: bool | None = None
    status: TenderStatus
    days_left_to_j120: int | None = None    # snapshot at import date
    board_after_j120: bool = False
    # where the tender is (#51): proposed by code from the object, or validated by a person; see locations.py
    zone: str | None = None
    governorate: str | None = None
    directorate: str | None = None           # in none of AFI's files: set by a person only
    location_status: Literal["validated", "proposed", "none"] = "none"

    @staticmethod
    def from_clean_rows(rows: list[dict[str, Any]]) -> list["TenderLot"]:
        """Build lots from clean/tenders_2026.json rows; assigns stable ids."""
        per_tender: dict[int, int] = {}
        for r in rows:
            per_tender[r["n"]] = per_tender.get(r["n"], 0) + 1
        seen: dict[int, int] = {}
        out = []
        for r in rows:
            n = r["n"]
            if per_tender[n] > 1:
                seen[n] = seen.get(n, 0) + 1
                lot_index, id_ = seen[n], f"{n}.{seen[n]}"
            else:
                lot_index, id_ = None, str(n)
            out.append(TenderLot(id=id_, lot_index=lot_index, **r))
        return out


class PlanItem(BaseModel):
    id: str                      # "tender-3" / "consultation-2"
    n: int
    kind: Literal["tender", "consultation"]
    object: str
    estimated_cost_kdt: float | None = None
    duration_days: int | None = None
    method: str | None = None
    procedure: str | None = None
    funding: str | None = None
    planned: dict[str, str | None] = {}

    @staticmethod
    def from_clean(data: dict[str, list[dict[str, Any]]]) -> list["PlanItem"]:
        items = []
        for group in ("tenders", "consultations"):
            for r in data.get(group, []):
                items.append(PlanItem(id=f"{r['kind']}-{r['n']}", **r))
        return items


LocationStatus = Literal["validated", "proposed", "none"]


def list_tenders(status: str | None = None, zone: str | None = None, governorate: str | None = None,
                 directorate: str | None = None, location_status: LocationStatus | None = None) -> list[TenderLot]:
    """Every lot with its location filled in (validated by a person, else proposed from the object).
    Each filter is an exact match on the filled-in value; None means no filter."""
    from modules.proc_contracts import service
    return service.list_tenders(status, zone, governorate, directorate, location_status)


def get_tender(n: int) -> list[TenderLot]:
    """All lots of tender n (empty list if unknown)."""
    return [t for t in list_tenders() if t.n == n]


def list_plan() -> list[PlanItem]:
    from modules.proc_contracts.service import repository
    return repository().list_plan()


class StepConflict(BaseModel):
    """A step whose date in the imported file differs from the date a person recorded in Rassed."""
    lot_id: str
    step: str
    imported: date                   # what AFI's file says
    recorded: date                   # what was confirmed in Rassed (kept)


class ReplaceReport(BaseModel):
    tender_lots: int
    plan_items: int
    reapplied_steps: int = 0         # recorded step dates put back on the imported lots
    conflicts: list[StepConflict] = []
    orphan_events: list[str] = []    # lots with recorded steps that are absent from the import
    orphan_entries: list[str] = []   # lots with contract record entries (#56) that are absent from the import


def replace_all(lots: list[TenderLot], plan: list[PlanItem]) -> ReplaceReport:
    """Replace every lot and plan item in the database. Step dates recorded by people (life-cycle
    events) are put back on the imported lots first: a recorded date wins over the file, and every
    difference is reported. The events themselves are never deleted (#65), nor are the contract record entries
    (#56): a lot that disappears or shifts is reported and its entries stay."""
    from modules.proc_contracts import service
    return service.replace_all(lots, plan)


# ---- life-cycle events (a human confirms every recorded step, BF18) ----------
Step = Literal["tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
               "commission_submission", "commission_file_complete", "board_date", "signature_date"]


class EventRejected(ValueError):
    """The event breaks a rule (not confirmed, future date, unknown lot...). Nothing was written."""


class ReadOnlyStore(RuntimeError):
    """The configured store (RASSED_TENDER_SOURCE=json) cannot record events."""


class LifecycleEvent(BaseModel):
    lot_id: str
    step: Step
    on: date
    recorded_by: str                 # the person who confirms
    confirmed: bool = False          # must be True: the agent prepares, a human decides
    correction: bool = False         # True to replace a date already recorded (note required)
    note: str | None = None


class RecordedEvent(BaseModel):
    id: int | None = None
    lot_id: str
    step: Step
    on: date
    previous: date | None            # date the step had before (corrections)
    recorded_by: str
    recorded_at: datetime
    correction: bool
    note: str | None
    status_before: TenderStatus
    status_after: TenderStatus
    flags: list[str] = []


def record_event(event: LifecycleEvent, *, session: SessionRef | None = None,
                 actor_kind: ActorKind = "user") -> RecordedEvent:
    """Record one step date for a lot, recompute its status and J-milestones, keep an
    append-only trace. Raises EventRejected or ReadOnlyStore."""
    from modules.proc_contracts import service
    return service.record_event(event, session=session, actor_kind=actor_kind)


def list_events(lot_id: str | None = None) -> list[RecordedEvent]:
    from modules.proc_contracts import service
    return service.list_events(lot_id)


# ---- the nine-phase contract record (#56): from the plan line to final settlement ------------
# Everything here records a fact that already happened; nothing is approved, paid, released, sent or signed.
Phase = Literal["planning", "bids", "committee_sessions", "contract", "service_orders",
                "payment_statements", "amendments", "acceptances", "guarantees"]
PHASES: tuple[Phase, ...] = ("planning", "bids", "committee_sessions", "contract", "service_orders",
                             "payment_statements", "amendments", "acceptances", "guarantees")  # to_confirm: D6
OPTIONAL_PHASES: frozenset[Phase] = frozenset({"amendments"})   # a contract with no amendment is complete
ContractStage = Literal["not_planned", "planned", "tendering", "awarded", "signed", "in_execution",
                        "provisionally_accepted", "finally_accepted", "settled"]
EntryLabel = Literal["recorded", "simulé"]
Money = Annotated[Decimal, Field(max_digits=18, decimal_places=3)]   # TND: three decimals, never a float
NOTE_MAX = 500


class EntryRejected(ValueError):
    """The entry breaks a rule (not confirmed, future date, unknown lot, duplicate...). Nothing was written."""


class _EntryBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lot_id: str
    on: date
    recorded_by: str                 # the person who records
    confirmed: bool = False          # must be True: records a fact, decides nothing (BF18)
    correction: bool = False         # True to replace an entry already recorded (note required)
    corrects: int | None = None      # id of the entry replaced; required with correction=True
    note: str | None = None
    label: EntryLabel = "recorded"   # "simulé" only for labelled sample data, never from the HTTP route


class BidReceived(_EntryBase):
    kind: Literal["bid"] = "bid"
    bidder: str
    amount_excl_vat: Money = Field(gt=0)


class CommitteeSessionEntry(_EntryBase):
    kind: Literal["committee_session"] = "committee_session"
    body: Literal["opening", "evaluation", "purchasing_commission", "markets_commission", "board"]
    number: str | None = None
    opinion: Literal["favourable", "unfavourable", "reserved"] | None = None


class ServiceOrder(_EntryBase):
    kind: Literal["service_order"] = "service_order"
    order: Literal["start", "stop", "resume"]
    number: str | None = None


class PaymentStatement(_EntryBase):
    kind: Literal["payment_statement"] = "payment_statement"
    statement: Literal["advance", "interim", "final"]
    number: int = Field(ge=1)
    amount_excl_vat: Money = Field(gt=0)


class Amendment(_EntryBase):
    kind: Literal["amendment"] = "amendment"
    number: int = Field(ge=1)
    amount_delta: Money = Decimal("0")      # may be negative
    days_delta: int = 0                     # may be negative


class Acceptance(_EntryBase):
    kind: Literal["acceptance"] = "acceptance"
    acceptance: Literal["provisional", "final"]
    with_reserves: bool = False


class GuaranteeLodged(_EntryBase):
    kind: Literal["guarantee"] = "guarantee"
    guarantee: Literal["bid", "performance", "retention", "advance"]
    amount: Money = Field(gt=0)
    reference: str | None = None


class GuaranteeReleased(_EntryBase):
    """The accountant released a guarantee: recorded after the fact, never ordered from here."""
    kind: Literal["guarantee_release"] = "guarantee_release"
    of_entry: int                            # id of the GuaranteeLodged entry


ExecutionEventName = Literal[
    "delivery", "statement_accepted", "payment_refused", "file_regularized", "payment_ordered",
    "payment_order_received", "payment_made", "settlement_received", "settlement_reviewed"]


class ExecutionEvent(_EntryBase):
    """A step of the payment chain or of the final settlement, recorded after it happened. It states a fact
    (delivery made, statement accepted, payment ordered or made...) and orders, pays and notifies nothing."""
    kind: Literal["execution_event"] = "execution_event"
    event: ExecutionEventName
    of_entry: int | None = None              # the statement (or acceptance) the event concerns, when it has one


RecordEntry = Annotated[Union[BidReceived, CommitteeSessionEntry, ServiceOrder, PaymentStatement, Amendment,
                              Acceptance, GuaranteeLodged, GuaranteeReleased, ExecutionEvent],
                        Field(discriminator="kind")]


class RecordedEntry(BaseModel):
    id: int | None = None
    entry: RecordEntry
    n: int                                   # tender number when recorded (D5)
    lot_label: str | None                    # lot label as written by AFI when recorded (D5)
    phase: Phase
    trigger: str | None                      # rules_draft.yaml trigger name (#76); None when none
    recorded_at: datetime
    superseded_by: int | None = None         # filled on read, never stored
    flags: list[str] = []


class PhaseStatus(BaseModel):
    phase: Phase
    covered: bool
    source: Literal["plan_link", "import", "recorded", "none"]
    entries: int                             # current entries of this phase


class PlanLine(BaseModel):
    plan_n: int | None
    status: Literal["confirmed", "proposed", "unmatched"]
    object: str | None = None


ExecutionDeadlineState = Literal["open", "overdue", "lapsed", "met", "met_late"]


class ExecutionDeadline(BaseModel):
    """A deadline of articles 101 to 104 started by a recorded entry. Computed on read from the catalogue, never
    stored; dates, ids and rule fields only. Information: it orders, pays and notifies nothing."""
    rule_id: str
    trigger: str                      # catalogue trigger name that started it
    trigger_entry: int                # id of the entry (or fallback order event) that started it
    about_entry: int                  # the statement or acceptance the chain concerns (the root)
    started_on: date
    due: date | None
    days_left: int | None             # while not met, else None
    state: ExecutionDeadlineState
    closed_by: int | None = None
    closed_on: date | None = None
    obligation: Literal["act", "window"]
    kind: Literal["legal", "contractual", "internal", "recommendation"]
    rule_status: Literal["active", "to_confirm", "inactive"]
    source: str
    article: str | None = None        # only when proc_rules reads the rule active
    version: str | None = None
    flags: list[str] = []
    simulated: bool = False


class ContractRecord(BaseModel):
    lot_id: str
    n: int
    plan_line: PlanLine
    stage: ContractStage
    phases: list[PhaseStatus]               # the nine, in PHASES order
    missing_phases: list[Phase]             # not covered, optional ones excluded, up to the stage reached
    timeline: list[RecordedEntry]           # current entries (corrected ones left out), by date then id
    lifecycle: list[RecordedEvent]          # the steps already recorded (signature included)
    original_amount: Decimal | None         # amount_tnd of the lot, to the millime
    current_amount: Decimal | None          # original + amendments
    total_paid: Decimal                     # sum of the statements
    contract_days: int | None
    current_days: int | None                # contract_days + amendments
    outstanding_guarantees: Decimal         # lodged and not released
    flags: list[str]
    simulated: bool                         # True as soon as one entry is « simulé »
    deadlines: list[ExecutionDeadline] = []  # computed on read from the entries, never stored


# rules_draft.yaml trigger each entry starts. The final statement starts none: it is the final settlement that
# art. 104 asks for after the final acceptance, so it closes a deadline instead of opening one.
ENTRY_TRIGGERS: dict[tuple[str, str | None], str] = {
    ("payment_statement", "interim"): "provisional_statement_received",
    ("acceptance", "provisional"): "acceptance",
    ("acceptance", "final"): "final_acceptance",
    ("execution_event", "delivery"): "delivery",
    ("execution_event", "statement_accepted"): "rights_established_or_file_regularized",
    ("execution_event", "file_regularized"): "rights_established_or_file_regularized",
    ("execution_event", "payment_order_received"): "payment_order_received",
    ("execution_event", "settlement_received"): "all_documents_received_by_commission",
}


def record_entry(entry: RecordEntry, *, session: SessionRef | None = None,
                 actor_kind: ActorKind = "user") -> RecordedEntry:
    """Record a completed fact of the contract (bid received, session held, statement received...).
    Append-only and audited; nothing is sent and nothing is approved. Raises EntryRejected or ReadOnlyStore."""
    from modules.proc_contracts import service
    return service.record_entry(entry, session=session, actor_kind=actor_kind)


def list_entries(lot_id: str | None = None) -> list[RecordedEntry]:
    """Every entry, oldest first, corrected ones included (`superseded_by` says which)."""
    from modules.proc_contracts import service
    return service.list_entries(lot_id)


def contract_record(lot_id: str, as_of: date | None = None) -> ContractRecord:
    """The full record of one lot, from its plan line to final settlement, as known on `as_of`.
    Read-only. Raises EntryRejected("lot inconnu") when the lot does not exist."""
    from modules.proc_contracts import service
    return service.contract_record(lot_id, as_of)


# ---- tender location: zone, governorate, directorate (#51) -----------------
class LocationRejected(ValueError):
    """The location change breaks a rule (not confirmed, unknown tender, nothing set...). Nothing was written."""


class LocationChange(BaseModel):
    """What a person validates for one tender (all its lots). The agent prepares, a human decides (BF18)."""
    n: int
    zone: str | None = None
    governorate: str | None = None
    directorate: str | None = None
    by: str                          # the person who validates
    confirmed: bool = False          # must be True
    note: str | None = None


class TenderLocation(BaseModel):
    """One validation, append-only: the latest row of a tender is its location; earlier rows are its history."""
    id: int | None = None
    n: int
    zone: str | None = None
    governorate: str | None = None
    directorate: str | None = None
    proposed_zone: str | None = None         # what code read from the object when the person decided
    proposed_governorate: str | None = None
    validated_by: str
    validated_at: datetime
    note: str | None = None


def set_tender_location(change: LocationChange) -> TenderLocation:
    """Validate or correct the location of tender n. Appends a row (nothing is overwritten) and writes
    an audit entry. Raises LocationRejected or ReadOnlyStore."""
    from modules.proc_contracts import service
    return service.set_tender_location(change)


def location_history(n: int) -> list[TenderLocation]:
    """Every validation of tender n, oldest first (empty when never validated)."""
    from modules.proc_contracts import service
    return service.location_history(n)


# ---- the nine phases of the specification (#68) ---------------------------------
# Planning (plan_items) and the award chain (STEPS, lifecycle_events) are upstream and already stored. The nine
# phases are the offers and the committee sessions (here), then the seven phases of the contract's life, which
# proc_execution owns (its contract.POST_AWARD_PHASES).
SPEC_PHASES = ("bids", "committee_sessions", "contract", "service_orders", "payment_statements",
               "amendments", "acceptances", "guarantees", "final_settlement")
PRE_AWARD_PHASES: dict[str, str] = {"bids": "bids", "committee_sessions": "committee_sessions"}   # phase -> table
BIDDER_REF_PATTERN = r"^[A-Za-z0-9._-]{1,32}$"   # an opaque offer code: never a company or person name, CIN or RNE
MAX_PHASE_NOTE_LENGTH = 2000
CommitteeBody = Literal["opening", "evaluation", "purchasing", "markets_commission", "board"]


class PhaseRejected(ValueError):
    """The record breaks a rule (not confirmed, future date, unknown lot...). French message, nothing was written."""


class BidRecord(BaseModel):
    """What a person submits for one offer received on a lot. The agent prepares, a human decides (BF18)."""
    lot_id: str
    bidder_ref: str = Field(pattern=BIDDER_REF_PATTERN)
    received_on: date
    amount_tnd: Decimal | None = Field(None, gt=0, max_digits=14, decimal_places=3)
    recorded_by: str
    confirmed: bool = False          # must be True
    note: str | None = Field(None, max_length=MAX_PHASE_NOTE_LENGTH)


class Bid(BaseModel):
    """A stored offer. Confidential by nature: it is never read by an agent or sent to a model."""
    id: int | None = None
    lot_id: str
    bidder_ref: str
    received_on: date
    amount_tnd: Decimal | None
    recorded_by: str
    recorded_at: datetime
    note: str | None
    confidential: Literal[True] = True


class CommitteeSessionRecord(BaseModel):
    """What a person submits for one session of a committee (opening, evaluation, purchasing, markets, board)."""
    body: CommitteeBody
    number: str = Field(min_length=1, max_length=64)
    held_on: date
    lot_ids: list[str] = Field(min_length=1)
    recorded_by: str
    confirmed: bool = False          # must be True
    note: str | None = Field(None, max_length=MAX_PHASE_NOTE_LENGTH)


class CommitteeSession(BaseModel):
    id: int | None = None
    body: CommitteeBody
    number: str
    held_on: date
    lot_ids: list[str]
    recorded_by: str
    recorded_at: datetime
    note: str | None


def record_bid(record: BidRecord, *, session: SessionRef | None = None, actor_kind: ActorKind = "user") -> Bid:
    """Store one offer received on a lot, confirmed by a named person, with an audit entry that carries no
    offer data. Raises PhaseRejected or ReadOnlyStore."""
    from modules.proc_contracts import service
    return service.record_bid(record, session=session, actor_kind=actor_kind)


def list_bids(lot_id: str) -> list[Bid]:
    """The offers of one lot, oldest first. `lot_id` is required: there is no listing of every offer."""
    from modules.proc_contracts import service
    return service.list_bids(lot_id)


def record_committee_session(record: CommitteeSessionRecord, *, session: SessionRef | None = None,
                             actor_kind: ActorKind = "user") -> CommitteeSession:
    """Store one committee session with the lots it examined. Raises PhaseRejected or ReadOnlyStore."""
    from modules.proc_contracts import service
    return service.record_committee_session(record, session=session, actor_kind=actor_kind)


def list_committee_sessions(lot_id: str | None = None) -> list[CommitteeSession]:
    """Sessions oldest first, only those that examined `lot_id` when it is given."""
    from modules.proc_contracts import service
    return service.list_committee_sessions(lot_id)


def phase_tables() -> dict[str, str]:
    """{phase: "proc_contracts.<table>"} for the phases this module owns, read from the declared tables."""
    from modules.proc_contracts.adapters import sql
    return {phase: sql.metadata.tables[f"{SCHEMA}.{table}"].fullname for phase, table in PRE_AWARD_PHASES.items()}


# ---- annual plan vs tracking table (#52) --------------------------------------
MatchReason = Literal[
    "no_plan_line_of_this_kind",     # e.g. supplies: the plan lists works, studies and supervision only
    "no_plan_line_in_this_zone",
    "titles_too_different",
    "plan_line_taken",               # the only fitting lines carry other tenders
    "no_plan_line_confirmed",        # a person said this tender has no plan line
]


class StepGap(BaseModel):
    """Planned month vs actual month of one step (YYYY-MM); months_late > 0 when late."""
    step: str                        # plan step (prepare_specifications, publish, ...)
    tracked_step: str | None         # the tracking-table date it is compared with, None when AFI tracks none
    planned: str | None
    actual: str | None
    months_late: int | None


class PlanMatch(BaseModel):
    """One tracked tender (all its lots) and the plan line it carries out."""
    n: int
    plan_n: int | None
    status: Literal["confirmed", "proposed", "unmatched"]
    decided_by_person: bool          # True when a person confirmed the link or said there is none
    score: float | None = None       # title similarity of a proposal (0 to 1)
    reason: MatchReason | None = None
    kind: str
    zone: str | None = None
    steps: list[StepGap] = []


class UnmatchedPlanLine(BaseModel):
    plan_n: int
    object: str
    kind: str
    zone: str | None = None


class PlanMatchReport(BaseModel):
    tenders: list[PlanMatch]                     # one per tracked tender, by tender number
    unmatched_plan_lines: list[UnmatchedPlanLine]   # plan tender lines no tracked tender carries out
    consultations_excluded: int                  # plan consultations: not in the tracking table
    to_decide: int                               # proposals and unmatched tenders no person has decided


class PlanLinkRejected(ValueError):
    """The decision breaks a rule (not confirmed, unknown tender or plan line...). Nothing was written."""


class PlanLinkChange(BaseModel):
    """A person decides which plan line tender n carries out, or that it has none (plan_n None)."""
    n: int
    plan_n: int | None
    by: str
    confirmed: bool = False          # must be True (BF18)
    note: str | None = None


class PlanLinkDecision(BaseModel):
    """Append-only: the latest decision of a tender wins; earlier ones are its history."""
    id: int | None = None
    n: int
    plan_n: int | None
    proposed_plan_n: int | None = None   # what code proposed when the person decided
    decided_by: str
    decided_at: datetime
    note: str | None = None


def match_plan() -> PlanMatchReport:
    """Link each tracked tender to its plan line: decisions by people first, then proposals computed
    from type, zone, title and amount. Read-only."""
    from modules.proc_contracts import service
    return service.match_plan()


def decide_plan_link(change: PlanLinkChange) -> PlanLinkDecision:
    """Record a person's decision for tender n. Raises PlanLinkRejected or ReadOnlyStore."""
    from modules.proc_contracts import service
    return service.decide_plan_link(change)


def plan_link_history(n: int) -> list[PlanLinkDecision]:
    from modules.proc_contracts import service
    return service.plan_link_history(n)


# ---- alerts (J-milestones of offer validity, legal deadlines) ---------------
AlertLevel = Literal["reminder", "due", "overdue", "escalation"]   # catalogue alert_levels
SEVERITY: dict[str, int] = {"escalation": 0, "overdue": 1, "due": 2, "reminder": 3}
AlertFamily = Literal["deadline", "integrity"]   # integrity: signals to review, never an accusation
INTEGRITY_READERS = frozenset({"procurement_officer", "director_general"})   # the roles that may read integrity rows


class LegalReference(BaseModel):
    """The legal 120 days beside the contractual J120; present only once the rule is cited."""
    rule_id: str
    due: date
    kind: Literal["legal", "contractual", "internal", "recommendation"]
    rule_status: Literal["active", "to_confirm", "inactive"]
    source: str
    article: str
    version: str
    flags: list[str] = []


class Alert(BaseModel):
    lot_id: str
    n: int
    lot_label: str                   # "AO 11, lot 2"
    milestone: str                   # j60 | j120_minus_45 | j90 | j120 | control_commission_opinion | a rule id of art. 101 to 104
    due: date
    days_left: int
    level: AlertLevel
    rule_id: str
    kind: Literal["legal", "contractual", "internal", "recommendation"]
    rule_status: Literal["active", "to_confirm", "inactive"]
    source: str
    audience: list[str]              # roles to inform (identity roles)
    message: str                     # French, for the screens
    flags: list[str] = []
    trigger_entry: int | None = None   # entry that started an execution deadline; None for tender milestones
    legal_reference: LegalReference | None = None   # J120 alert, or an execution alert whose rule is confirmed (article and version)
    family: AlertFamily = "deadline"
    evidence: IntegrityEvidence | None = None       # integrity alert only: rule inputs and threshold, no name


def alert_key(alert: Alert) -> str:
    """The stored identity of an alert. Consumers use this and never rebuild the key."""
    from modules.proc_contracts import service
    return service.alert_key(alert)


def list_alerts(as_of: date | None = None, levels: list[AlertLevel] | None = None,
                n: int | None = None) -> list[Alert]:
    """Active alerts, most severe first, computed now and not stored. Informational: nothing is sent."""
    from modules.proc_contracts import service
    return service.list_alerts(as_of, levels, n)


# ---- stored alerts: status and history (#47, #66) ---------------------------
AlertStatus = Literal["new", "acknowledged", "resolved"]
AlertAction = Literal["raised", "level_changed", "seen_again", "acknowledged", "resolved",
                      "notified", "notify_failed", "evidence_changed"]   # history column: free text, 16 characters at most


class AlertNotFound(LookupError):
    """No stored alert with this id."""


class AlertRejected(ValueError):
    """The action breaks a rule (alert resolved or already acknowledged, no author). Nothing was written."""


class StoredAlert(BaseModel):
    """One row per (subject, milestone), a lot or a plan line: the level moves inside the row, every change is in
    the history. `family` tells a deadline row from an integrity signal."""
    id: int | None = None
    alert_key: str                   # "<lot_id>:<milestone>[:e<entry>]", stable across level changes
    lot_id: str
    n: int
    milestone: str
    level: AlertLevel
    due: date
    days_left: int
    rule_id: str
    kind: Literal["legal", "contractual", "internal", "recommendation"]
    rule_status: Literal["active", "to_confirm", "inactive"]
    source: str
    message: str                     # French, as of the last sync
    audience: list[str]              # identity roles to inform; nothing is sent from here
    flags: list[str] = []
    legal_reference: LegalReference | None = None
    family: AlertFamily = "deadline"
    evidence: IntegrityEvidence | None = None
    status: AlertStatus
    first_raised_at: datetime
    last_seen_at: datetime
    resolved_at: datetime | None = None


class AlertHistoryEntry(BaseModel):
    id: int | None = None
    alert_id: int | None = None
    at: datetime
    action: AlertAction
    by: str | None = None            # None for the system (daily sync)
    note: str | None = None          # French


class AlertChange(BaseModel):
    """One stored alert the day's sync raised or moved to a new level: what a morning message is about."""
    alert: StoredAlert
    action: Literal["raised", "level_changed", "evidence_changed"]
    at: datetime


class AlertSyncReport(BaseModel):
    as_of: date
    active: int                      # alerts active on as_of
    raised: int                      # new alerts
    level_changed: int
    seen_again: int                  # resolved alerts that became active again
    resolved: int
    unchanged: int
    published: int                   # proc_contracts.alert_raised events sent on the bus (deadline rows only)
    by_level: dict[str, int]
    integrity_active: int = 0        # integrity signals active on as_of
    integrity_error: str | None = None   # class name of the failure that left the integrity rows untouched


class IntegrityCoverage(BaseModel):
    """What one integrity rule could evaluate today: counts only, never a list of subjects."""
    rule_id: str
    kind: Literal["legal", "contractual", "internal", "recommendation"]
    status: Literal["active", "to_confirm", "inactive"]
    evaluated: int
    signals: int
    not_evaluated: dict[str, int] = {}   # reason -> number of subjects


class IntegrityRun(BaseModel):
    alerts: list[Alert]
    coverage: list[IntegrityCoverage]


class IntegrityView(BaseModel):
    """Stored integrity rows (unresolved first) and the coverage computed now. Read only, internal."""
    alerts: list[StoredAlert]
    coverage: list[IntegrityCoverage]
    as_of: date


class AuditRepairReport(BaseModel):
    checked: int                     # history rows and recorded steps examined
    written: int                     # audit entries that were missing and are now written


def repair_audit_trail() -> AuditRepairReport:
    """Write the audit entries missing for committed alert history and recorded steps. Idempotent.
    Raises AuditWriteFailed (from modules.audit.contract) when a write fails."""
    from modules.proc_contracts import service
    return service.repair_audit_trail()


def sync_alerts(as_of: date | None = None) -> AlertSyncReport:
    """Store today's alerts: insert new ones, move levels, resolve the ones no longer active, with
    history. Idempotent for a given day. Publishes `proc_contracts.alert_raised` only for new alerts
    and level changes. Nothing is sent to people (BF18). Raises ReadOnlyStore on the JSON store."""
    from modules.proc_contracts import service
    return service.sync_alerts(as_of)


def integrity_alerts(as_of: date | None = None) -> IntegrityView:
    """The stored integrity signals (unresolved first, then those resolved in the last 30 days) and, per integrity
    rule, what could and could not be evaluated today (counts only). Read only, decides nothing, never sent to a
    model. A signal is something for a person to review, not an accusation."""
    from modules.proc_contracts import service
    return service.integrity_view(as_of)


def alert_family(alert_id: int) -> AlertFamily:
    """The family of one stored alert ("deadline" or "integrity"). Read only, never sent to a model.
    Raises AlertNotFound."""
    from modules.proc_contracts import service
    return service.alert_family(alert_id)


# ---- notifications to AFI staff (#47): internal information, decides nothing (BF18) -------
class NotificationReport(BaseModel):
    as_of: date
    configured: bool                 # False: no token or no chat id, nothing was tried
    sent: int = 0                    # messages sent (one per alert and role)
    failed: int = 0                  # still failing after two retries; written to the history
    already_sent: int = 0            # this change was already sent to that role (rerun)
    no_chat: int = 0                 # the role has no chat id in TELEGRAM_CHAT_IDS


class NotifyTestResult(BaseModel):
    role: str
    sent: bool
    reason: str | None = None        # not_configured | no_chat_for_role | HTTP 401 | ConnectError ...


class FileSender(Protocol):
    """Port: sends one file with a text caption to the chat configured for a role. Separate from `Notifier`,
    which stays text-only."""
    channel: str

    def roles(self) -> frozenset[str]: ...
    def send_document(self, role: str, filename: str, data: bytes, mime_type: str, caption: str) -> None: ...


class BriefingDelivery(BaseModel):
    """What happened to the morning briefing on its way to the roles. Never carries the text or the audio."""
    configured: bool
    channel: Literal["telegram"] = "telegram"
    sent: list[str] = []             # roles reached
    failed: dict[str, str] = {}      # role -> safe reason (class name / "HTTP 4xx"), never a token
    kind: Literal["audio", "text", "none"] = "none"


def send_briefing(text: str, roles: Sequence[str] = ("director_general",), *, audio: bytes | None = None,
                  filename: str = "briefing.wav", mime_type: str = "audio/wav",
                  sender: FileSender | None = None, notifier: "Notifier | None" = None) -> BriefingDelivery:
    """Send the morning briefing to `roles`: the audio file with `text` as caption when audio is given, else
    `text` alone. Not configured: `configured=False` and nothing is tried. Nothing else is sent; the caller
    adds the BF18 sentence."""
    from modules.proc_contracts import deliver
    return deliver.send_briefing(text, roles, audio=audio, filename=filename, mime_type=mime_type,
                                 sender=sender, notifier=notifier)


def notify_alerts(as_of: date | None = None) -> NotificationReport:
    """Send one short French message per audience role for each alert the day's sync raised or moved
    to a new level; nothing for an alert only seen again, nothing twice for the same change. Each send
    is written to the alert history ("notified" or "notify_failed"). Not configured: nothing is sent."""
    from modules.proc_contracts import notify, service
    from kernel.config import get_settings
    return notify.notify_alerts(as_of or get_settings().today(), service.repository())


def notify_test(role: str) -> NotifyTestResult:
    """Send one message marked TEST to the chat configured for `role`. Writes no history."""
    from modules.proc_contracts import notify
    return notify.notify_test(role)


def list_stored_alerts(status: AlertStatus | None = None, level: AlertLevel | None = None,
                       n: int | None = None, family: AlertFamily = "deadline") -> list[StoredAlert]:
    """Stored alerts of one family (deadline unless asked), unresolved and most severe first."""
    from modules.proc_contracts import service
    return service.list_stored_alerts(status, level, n, family=family)


def alerts_changed_on(as_of: date, family: AlertFamily = "deadline") -> list[AlertChange]:
    """Unresolved stored alerts of one family (deadline unless asked) whose day's sync wrote a system `raised`,
    `level_changed` or `evidence_changed` row dated `as_of`: the latest row per alert, most severe first,
    then due date, then lot id."""
    from modules.proc_contracts import service
    return service.alerts_changed_on(as_of, family=family)


def get_alert_history(alert_id: int) -> list[AlertHistoryEntry]:
    """History of one stored alert, oldest first. Raises AlertNotFound."""
    from modules.proc_contracts import service
    return service.get_alert_history(alert_id)


def acknowledge_alert(alert_id: int, by: str, note: str | None = None, *, session: SessionRef | None = None,
                      actor_kind: ActorKind = "user") -> StoredAlert:
    """A person acknowledges an alert: only the status and the history change; nothing is sent,
    notified or approved. Raises AlertNotFound or AlertRejected."""
    from modules.proc_contracts import service
    return service.acknowledge_alert(alert_id, by, note, session=session, actor_kind=actor_kind)


def health() -> ModuleHealth:
    from modules.proc_contracts import service
    return service.health()


def snapshot_as_of(lots: list[TenderLot], as_of: date) -> list[TenderLot]:
    """Copies of the lots as known on `as_of`: later step dates and what came with them are hidden,
    status and derived fields recomputed (backtests without look-ahead). Pure."""
    from modules.proc_contracts import service
    return service.snapshot_as_of(lots, as_of)


# ---- plan lookup for a purchase not yet tracked (#161) --------------------------
class PlanLineCheck(BaseModel):
    """Is a purchase being prepared in the annual plan? Read only, internal; computed by code from the plan."""
    status: Literal["found", "not_found", "to_decide", "plan_not_loaded"]
    reason: Literal["matched", "no_line_of_this_kind", "below_similarity", "several_close_lines", "plan_empty"] | None = None
    plan_n: int | None = None
    plan_label: str | None = None
    score: float | None = None
    amount_gap: float | None = None   # |log(estimate / plan estimate)|, as plan_matching.amount_gap; None when unknown
    label: Literal["internal"] = "internal"


def find_plan_line(object_text: str, nature: str, estimate_ttc: Decimal | None = None) -> PlanLineCheck:
    """Look the purchase up in the annual plan: found, not found, several close lines, or plan not loaded.

    The estimate (confidential) is only compared with the plan's own estimates and never stored."""
    from modules.proc_contracts import service
    return service.find_plan_line(object_text, nature, estimate_ttc)
