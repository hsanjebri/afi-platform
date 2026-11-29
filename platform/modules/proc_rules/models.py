"""proc_rules models (re-exported by contract.py)."""
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from kernel.results import RuleKind, RuleStatus

AlertLevel = Literal["reminder", "due", "overdue", "escalation"]
DeadlineType = Literal["deadline", "checkpoint"]  # checkpoint: reminder / due only, nothing to "complete"


class AlertPolicy(BaseModel):
    reminder_days_before: int        # catalogue: alert_levels.reminder_days_before
    escalation_after_days: int       # NOT in the catalogue: assumption, to confirm (spec section VI)
    levels: list[AlertLevel]
    source: str
    kind: RuleKind = "internal"
    status: RuleStatus = "to_confirm"


class DeadlineRule(BaseModel):
    id: str
    kind: RuleKind
    source: str
    status: RuleStatus
    trigger: str | None = None
    days: int | None = None
    day_type: str | None = None
    rule: str | None = None
    article: str | None = None       # legal rule only, and only when it reads active: the article read
    version: str | None = None       # legal rule only, and only when it reads active: the version read


DayType = Literal["calendar", "working"]


class Suspension(BaseModel):
    """A period during which a deadline stops running. It counts only with a dated document and the
    person who validated it (#46); otherwise it is ignored and the result says so."""
    start: date
    end: date
    document: str | None = None      # reference of the dated document (decision, letter...)
    validated_by: str | None = None
    reason: str | None = None

    @property
    def counts(self) -> bool:
        return bool((self.document or "").strip() and (self.validated_by or "").strip()
                    and self.start <= self.end)


DocumentKind = Literal["legal", "contractual", "internal", "recommendation"]
PREPARATION_NATURES = ("works", "supplies", "services", "studies")


class PreparationDocument(BaseModel):
    """A document to prepare before launching a tender, as the catalogue lists it for a nature."""
    doc: str
    natures: list[str]
    article: str | None = None       # null until a person has read the decree for this document
    version: str | None = None
    kind: DocumentKind
    status: str                      # the catalogue's declared status ("to_confirm" until a person confirmed it)
    flags: list[str]                 # holds "to_confirm" while the article or version is missing or not confirmed


class EvaluationScreening(BaseModel):
    """Parameters of the offer screening on the opening table, as the catalogue declares them."""
    rule_id: str
    low_ratio: Decimal               # an offer below low_ratio x the median of the others is flagged
    high_ratio: Decimal              # an offer above high_ratio x the median of the others is flagged
    min_offers: int                  # below this count no ratio is computed
    kind: RuleKind
    status: RuleStatus
    article: str | None = None       # only when the rule is active and both article and version are filled
    version: str | None = None
    flags: list[str]                 # "to_confirm" until confirmed; "inactive" when the rule is inactive
