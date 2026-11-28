"""Article 50: where an estimated value falls against the simplified-procedure range, and which procedure follows.

Pure functions of the category, the estimated value including tax and the catalogue: no model, no guess.
While the inclusiveness of the bounds is not confirmed, a value exactly on a bound gets no procedure."""
from decimal import Decimal, InvalidOperation

from kernel.results import RuleResult
from modules.proc_rules.adapters.yaml_catalogue import (
    ARTICLE_50_ID, PLACEHOLDER, Catalogue, _valid_procedure, get_catalogue, status_flags,
)
from modules.proc_rules.citations import citation_state

ON_BOUND = "on_bound_to_confirm"
_ZONE_PROCEDURE_KEY = {"simplified_range": "procedure_in_range", "below_min": "procedure_below_min",
                       "above_max": "procedure_above_max"}


def _amount(value: int | Decimal | float) -> Decimal:
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("estimated_ttc must be a number") from exc
    if not number.is_finite():
        raise ValueError("estimated_ttc must be a finite number")
    if number < 0:
        raise ValueError("estimated_ttc must be >= 0")
    return number


def article_50_check(category: str, estimated_ttc: int | Decimal | float, cat: Catalogue | None = None) -> RuleResult:
    """Where an estimated value (TTC) falls against the art. 50 simplified-procedure range.
    The category must be given explicitly: never deduced from a title. A value exactly on a bound is
    `on_bound_to_confirm` unless the rule reads active, in which case the confirmed inclusiveness decides."""
    cat = cat or get_catalogue()
    th = cat.thresholds
    state = citation_state(th.get("id", ARTICLE_50_ID), cat)
    cats = th["categories"]
    if category not in cats:
        raise ValueError(f"unknown category {category!r}; expected one of {sorted(cats)}")
    value = _amount(estimated_ttc)
    lo, hi = cats[category]["min"], cats[category]["max"]
    lo_d, hi_d = Decimal(str(lo)), Decimal(str(hi))
    status = state.status
    active = status == "active"
    flags = status_flags(status)
    details = {"min": lo, "max": hi, "bounds_inclusive": th.get("bounds_inclusive"),
               "article": state.article if active else None, "version": state.version if active else None}
    if value < lo_d:
        zone = "below_min"
    elif value > hi_d:
        zone = "above_max"
    elif value in (lo_d, hi_d):
        on_lower = value == lo_d
        if active:
            inclusive = th["bounds_inclusive"]["lower" if on_lower else "upper"]
            zone = "simplified_range" if inclusive else ("below_min" if on_lower else "above_max")
        else:
            zone = ON_BOUND
            flags.append("at_boundary_inclusivity_to_confirm")
            details["zone_if_inclusive"] = "simplified_range"
            details["zone_if_exclusive"] = "below_min" if on_lower else "above_max"
    else:
        zone = "simplified_range"
    return RuleResult(
        rule_id=ARTICLE_50_ID, value=zone, unit="zone",
        formula="below_min if v < min; above_max if v > max; on a bound, the confirmed inclusiveness decides "
                "(on_bound_to_confirm until confirmed); else simplified_range (v = estimated TTC)",
        inputs={"category": category, "estimated_ttc": estimated_ttc}, source=th["source"],
        kind="legal", status=status, flags=flags, details=details,
    )


def select_procedure(category: str, estimated_ttc: int | Decimal | float, cat: Catalogue | None = None) -> RuleResult:
    """The procedure article 50 names for a category and an estimated value TTC, or why there is none.

    Outcomes: `procedure` (value is the catalogue's procedure), `to_confirm_by_person` (value exactly on a bound
    whose inclusiveness is not confirmed), `undetermined` (the catalogue names no valid procedure for the zone)."""
    cat = cat or get_catalogue()
    check = article_50_check(category, estimated_ttc, cat)
    zone = check.value
    value: str | None = None
    if zone == ON_BOUND:
        outcome, reason = "to_confirm_by_person", "bound_inclusiveness_to_confirm"
    else:
        candidate = cat.thresholds.get(_ZONE_PROCEDURE_KEY[zone])
        if _valid_procedure(candidate) and candidate != PLACEHOLDER:
            outcome, reason, value = "procedure", None, candidate
        else:
            outcome, reason = "undetermined", f"procedure_{zone}_not_in_catalogue"
    return RuleResult(
        rule_id=ARTICLE_50_ID, value=value, unit="procedure",
        formula="procedure named by the catalogue for the zone of article_50_check; none on an unconfirmed bound "
                "or when the catalogue names none",
        inputs=check.inputs, source=check.source, kind="legal", status=check.status,
        flags=list(check.flags), details={"zone": zone, "outcome": outcome, "reason": reason,
                                          "article": check.details["article"], "version": check.details["version"]},
    )
