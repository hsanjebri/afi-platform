from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query

from modules.proc_rules.contract import RuleResult, late_penalty

router = APIRouter(prefix="/rules", tags=["rules"])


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
