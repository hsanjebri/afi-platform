"""Evaluation table models. Every number is a Decimal; nothing here names, orders by price or recommends anyone."""
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

FlagKind = Literal["legal", "contractual", "internal", "recommendation"]
FlagStatus = Literal["active", "to_confirm", "inactive"]
Label = Literal["recorded", "simulé"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScreeningParams(_Model):
    """This module's own copy of the screening parameters (the service maps the proc_rules model onto it)."""
    rule_id: str
    low_ratio: Decimal
    high_ratio: Decimal
    min_offers: int
    kind: FlagKind
    status: FlagStatus
    article: str | None = None
    version: str | None = None
    flags: list[str] = []


class EvaluationFlag(_Model):
    code: str
    kind: FlagKind
    rule_id: str | None = None
    status: FlagStatus | None = None     # None for a data check that rests on no rule
    article: str | None = None
    version: str | None = None
    flags: list[str] = []


class OfferRow(_Model):
    position: int                        # 1-based order of receipt
    entry_id: int | None
    bidder: str
    received_on: date
    amount_excl_vat: Decimal
    deviation_from_others_pct: Decimal | None   # signed percent against the median of the other offers
    label: Label
    flags: list[EvaluationFlag] = []


class SessionRow(_Model):
    entry_id: int | None
    body: str
    number: str | None
    held_on: date
    opinion: str | None
    label: Label


class OfferStatistics(_Model):
    count: int
    minimum: Decimal
    maximum: Decimal
    median: Decimal
    spread_pct: Decimal                  # (maximum - minimum) / median x 100, one decimal


class EvaluationTable(_Model):
    lot_id: str
    n: int
    lot_label: str | None
    as_of: date
    opening: date | None
    j120: date | None
    days_to_j120: int | None             # signed: negative once J120 has passed
    evaluation_days: int | None
    offers: list[OfferRow]
    sessions: list[SessionRow]
    statistics: OfferStatistics | None
    flags: list[EvaluationFlag]
    simulated: bool
    label: Label
    level: Literal["confidential"] = "confidential"
