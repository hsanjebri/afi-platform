"""proc_rules models (re-exported by contract.py)."""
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
