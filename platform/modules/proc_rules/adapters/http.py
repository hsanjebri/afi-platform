"""proc_rules HTTP adapter: the late penalty, and the human decisions on internal rules.

Who decides always comes from the session, never from the body. Roles are enforced by the API's permission table
(app.access); the decision routes also refuse a role outside INTERNAL_ROLES themselves. An error body is a fixed
code and never carries the reason, the fingerprint or any note text.
"""
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

from modules.proc_rules.contract import (
    INTERNAL_ROLES, INTERNAL_RULE_IDS, CitationState, InternalDecisionNotAudited, InternalDecisionRefused, RuleDecision,
    RuleResult, citation_state, deactivate_internal_rule, late_penalty, list_rule_decisions, undo_internal_decision,
    validate_internal_rule,
)

router = APIRouter(prefix="/rules", tags=["rules"])

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
_STATUS = {"unknown_rule": 404, "role_not_allowed": 403, "machine_identity": 403, "reason_required": 422,
           "not_an_internal_rule": 422, "note_not_received": 409, "fingerprint_mismatch": 409,
           "nothing_to_undo": 409}


class ValidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    note_ref: str | None = Field(None, max_length=64)
    reason: Reason


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Reason


@router.get("/penalty", response_model=RuleResult)
def get_penalty(
    amount_excl_vat: Decimal = Query(..., ge=0, description="contract amount excl. VAT (TND)"),
    daily_rate: str = Query(..., description="daily rate set in the contract, e.g. 1/600"),
    days_late: int = Query(..., ge=0),
    final_amount_excl_vat: Decimal | None = Query(None, ge=0, description="defaults to amount_excl_vat"),
) -> RuleResult:
    """Late penalty, capped at 5% of the final amount excl. VAT. Requires human validation."""
    try:
        return late_penalty(amount_excl_vat, daily_rate, days_late, final_amount_excl_vat)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


def _person(request: Request) -> tuple[str, str]:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    roles = [r for r in user.roles if r in INTERNAL_ROLES]
    if not roles:
        raise HTTPException(403, "Rôle non autorisé.")
    return user.display_name, sorted(roles)[0]


def _check_rule(rule_id: str) -> None:
    if rule_id not in INTERNAL_RULE_IDS:
        raise HTTPException(404, "Règle interne introuvable.")


def _run(action, rule_id: str, request: Request, *args) -> RuleDecision:
    _check_rule(rule_id)
    name, role = _person(request)
    try:
        return action(rule_id, name, role, *args, allowed_roles=INTERNAL_ROLES)
    except InternalDecisionRefused as e:
        raise HTTPException(_STATUS.get(e.reason, 422), f"Décision refusée : {e.reason}.") from None
    except InternalDecisionNotAudited:
        raise HTTPException(503, "Décision annulée : l'audit n'a pas pu être écrit.") from None


@router.get("/internal", response_model=list[CitationState])
def get_internal_rules() -> list[CitationState]:
    """The internal rules with their state (active, inactive or review needed) and the fingerprint to confirm."""
    return [citation_state(rid) for rid in sorted(INTERNAL_RULE_IDS)]


@router.get("/internal/{rule_id}/decisions", response_model=list[RuleDecision])
def get_internal_decisions(rule_id: str) -> list[RuleDecision]:
    _check_rule(rule_id)
    return list_rule_decisions(rule_id)


@router.post("/internal/{rule_id}/validate", response_model=RuleDecision)
def post_validate(rule_id: str, body: ValidateIn, request: Request) -> RuleDecision:
    """A person activates an internal rule by naming the fingerprint of the snapshot they reviewed."""
    return _run(lambda rid, n, r, **kw: validate_internal_rule(rid, n, r, body.fingerprint, body.note_ref,
                                                               body.reason, **kw), rule_id, request)


@router.post("/internal/{rule_id}/deactivate", response_model=RuleDecision)
def post_deactivate(rule_id: str, body: ReasonIn, request: Request) -> RuleDecision:
    return _run(deactivate_internal_rule, rule_id, request, body.reason)


@router.post("/internal/{rule_id}/undo", response_model=RuleDecision)
def post_undo(rule_id: str, body: ReasonIn, request: Request) -> RuleDecision:
    return _run(undo_internal_decision, rule_id, request, body.reason)
