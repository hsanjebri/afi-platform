"""Shared result envelope: every computed fact carries its formula and source."""
from typing import Any, Literal

from pydantic import BaseModel, Field

RuleKind = Literal["legal", "contractual", "internal", "recommendation"]
RuleStatus = Literal["active", "to_confirm", "inactive"]

SIMULATED = "simulé"   # result of a simulation on thin data
OBSERVED = "constaté"   # established fact (e.g. offers already expired)


class RuleResult(BaseModel):
    rule_id: str
    value: Any
    unit: str | None = None
    formula: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    source: str
    kind: RuleKind
    status: RuleStatus
    flags: list[str] = Field(default_factory=list)
    simulated: bool = False
    details: dict[str, Any] = Field(default_factory=dict)
