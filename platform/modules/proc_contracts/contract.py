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


# ---- planned (feat/j120-alerts): life-cycle events and J120 alerts ------------
AlertLevel = Literal["reminder", "due", "overdue", "escalation"]   # rules_draft.yaml alert_levels


class LifecycleEvent(BaseModel):
    lot_id: str
    step: str                   # one of STEPS
    on: date
    recorded_by: str            # a human confirms every recorded step (BF18)
    note: str | None = None


class Alert(BaseModel):
    lot_id: str
    milestone: Literal["j60", "j90", "j120_minus_45", "j120"]
    due: date
    level: AlertLevel
    days_left: int
    rule_id: str = "offer_validity_j120"


def record_event(event: LifecycleEvent) -> LifecycleEvent:
    from modules.proc_contracts import service
    return service.record_event(event)


def list_alerts(as_of: date | None = None, levels: list[AlertLevel] | None = None) -> list[Alert]:
    from modules.proc_contracts import service
    return service.list_alerts(as_of, levels)


def health() -> ModuleHealth:
    from modules.proc_contracts import service
    return service.health()
