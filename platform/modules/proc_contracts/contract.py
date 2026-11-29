"""proc_contracts public contract: tender lots, annual plan items, life-cycle events, alerts."""
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel

from kernel.health import ModuleHealth
from modules.audit.contract import ActorKind
from modules.identity.contract import SessionRef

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


def replace_all(lots: list[TenderLot], plan: list[PlanItem]) -> ReplaceReport:
    """Replace every lot and plan item in the database. Step dates recorded by people (life-cycle
    events) are put back on the imported lots first: a recorded date wins over the file, and every
    difference is reported. The events themselves are never deleted (#65)."""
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
    milestone: str                   # j60 | j120_minus_45 | j90 | j120 | control_commission_opinion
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
    legal_reference: LegalReference | None = None   # J120 alert only, and only when cited


def list_alerts(as_of: date | None = None, levels: list[AlertLevel] | None = None,
                n: int | None = None) -> list[Alert]:
    """Active alerts, most severe first, computed now and not stored. Informational: nothing is sent."""
    from modules.proc_contracts import service
    return service.list_alerts(as_of, levels, n)


# ---- stored alerts: status and history (#47, #66) ---------------------------
AlertStatus = Literal["new", "acknowledged", "resolved"]
AlertAction = Literal["raised", "level_changed", "seen_again", "acknowledged", "resolved",
                      "notified", "notify_failed"]   # history column: free text, 16 characters at most


class AlertNotFound(LookupError):
    """No stored alert with this id."""


class AlertRejected(ValueError):
    """The action breaks a rule (alert resolved or already acknowledged, no author). Nothing was written."""


class StoredAlert(BaseModel):
    """One row per (lot, milestone): the level moves inside the row, every change is in the history."""
    id: int | None = None
    alert_key: str                   # "<lot_id>:<milestone>", stable across level changes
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


class AlertSyncReport(BaseModel):
    as_of: date
    active: int                      # alerts active on as_of
    raised: int                      # new alerts
    level_changed: int
    seen_again: int                  # resolved alerts that became active again
    resolved: int
    unchanged: int
    published: int                   # proc_contracts.alert_raised events sent on the bus
    by_level: dict[str, int]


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
                       n: int | None = None) -> list[StoredAlert]:
    """Stored alerts, unresolved and most severe first."""
    from modules.proc_contracts import service
    return service.list_stored_alerts(status, level, n)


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

# ---- document file check: pieces and clauses of the AO file (art. 29 and 30, #59) -----------
# A file is NEVER declared complete by code: code signals what is missing; only a person may
# draw a final conclusion. Every check is append-only: a correction adds a new row.

DocumentKind = Literal["piece", "clause"]


class DocumentCheckRejected(ValueError):
    """The check breaks a rule (not confirmed, tender unknown...). Nothing was written."""


class DocumentCheck(BaseModel):
    """One recorded check: whether a required piece (art. 29) or clause (art. 30) is present."""
    id: int | None = None
    n: int                           # tender number
    item_id: str                     # catalogue id, e.g. "cahier_des_charges"
    article: str                     # "29" or "30"
    kind: DocumentKind               # "piece" or "clause"
    present: bool
    note: str | None = None
    checked_by: str                  # the person who recorded the check
    checked_at: datetime


class DocumentCheckChange(BaseModel):
    """What a person records about one item of a tender's AO file. The agent prepares; a person decides."""
    n: int
    item_id: str
    article: str
    kind: DocumentKind
    present: bool
    checked_by: str
    confirmed: bool = False          # must be True (BF18)
    note: str | None = None


class DocumentCheckItem(BaseModel):
    """One required item from the catalogue and its check status (present / missing / not yet checked)."""
    item_id: str
    article: str                     # "29" or "30"
    kind: DocumentKind
    label: str                       # localised label from the catalogue
    present: bool | None             # None when never checked
    note: str | None = None


class TenderFileReport(BaseModel):
    """The file-check report for one tender. NEVER declares the file complete."""
    n: int
    nature: str | None               # "ordinary" | "simplified" | "framework" | None
    items: list[DocumentCheckItem]   # all required items for this nature, with their check status
    missing: list[str]               # item_ids of items recorded as absent
    unchecked: list[str]             # item_ids never checked yet
    # INVARIANT: missing and unchecked are never empty at the same time as "complete"
    # This field is intentionally absent: code never declares a file complete.


def record_document_check(change: DocumentCheckChange, *, session: SessionRef | None = None,
                           actor_kind: ActorKind = "user") -> DocumentCheck:
    """Record one piece or clause check for tender n. Appends a row (nothing is overwritten).
    Raises DocumentCheckRejected or ReadOnlyStore."""
    from modules.proc_contracts import service
    return service.record_document_check(change, session=session, actor_kind=actor_kind)


def tender_file_report(n: int, language: str = "fr") -> TenderFileReport:
    """Read the catalogue requirements for tender n's nature and overlay the recorded checks.
    Returns ALL required items with their status (present / missing / not yet checked).
    Never declares the file complete."""
    from modules.proc_contracts import service
    return service.tender_file_report(n, language)
