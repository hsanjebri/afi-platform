"""proc_contracts public contract: tender lots, annual plan items, life-cycle events, alerts."""
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel

from kernel.health import ModuleHealth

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


def list_tenders(status: str | None = None) -> list[TenderLot]:
    from modules.proc_contracts.service import repository
    lots = repository().list_lots()
    return [t for t in lots if status is None or t.status == status]


def get_tender(n: int) -> list[TenderLot]:
    """All lots of tender n (empty list if unknown)."""
    return [t for t in list_tenders() if t.n == n]


def list_plan() -> list[PlanItem]:
    from modules.proc_contracts.service import repository
    return repository().list_plan()


def replace_all(lots: list[TenderLot], plan: list[PlanItem]) -> dict[str, int]:
    """Replace every lot and plan item in the database (one transaction)."""
    from modules.proc_contracts import service
    return service.replace_all(lots, plan)


# ---- life-cycle events (a human confirms every recorded step, BF18) ----------
Step = Literal["tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
               "commission_submission", "board_date", "signature_date"]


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


def record_event(event: LifecycleEvent) -> RecordedEvent:
    """Record one step date for a lot, recompute its status and J-milestones, keep an
    append-only trace. Raises EventRejected or ReadOnlyStore."""
    from modules.proc_contracts import service
    return service.record_event(event)


def list_events(lot_id: str | None = None) -> list[RecordedEvent]:
    from modules.proc_contracts import service
    return service.list_events(lot_id)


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
    """Active alerts, most severe first. Informational: nothing is sent to anyone."""
    from modules.proc_contracts import service
    return service.list_alerts(as_of, levels, n)


def health() -> ModuleHealth:
    from modules.proc_contracts import service
    return service.health()


def snapshot_as_of(lots: list[TenderLot], as_of: date) -> list[TenderLot]:
    """Copies of the lots as known on `as_of`: later step dates and what came with them are hidden,
    status and derived fields recomputed (backtests without look-ahead). Pure."""
    from modules.proc_contracts import service
    return service.snapshot_as_of(lots, as_of)
