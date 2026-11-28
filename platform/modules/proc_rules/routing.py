"""Committee routing: which committee is competent for a case, from the thresholds held as data in the catalogue.

A pure function of the case and the catalogue: no model, no guess. A committee is named only when every routing
rule of the stage reads active and exactly one route matches; anything else is `undetermined` with a reason."""
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from kernel.results import RuleResult
from modules.proc_rules.adapters.yaml_catalogue import Catalogue, get_catalogue, status_flags
from modules.proc_rules.citations import citation_state

ROUTING_ID = "committee_routing"


class CommitteeCase(BaseModel):
    stage: str = Field(pattern=r"^[a-z_]{1,32}$")
    category: str | None = None
    estimated_ttc: Decimal = Field(ge=0, allow_inf_nan=False)  # estimated value including tax


def _bound(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("bound must be a number")
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("bound must be finite")
    return number


def _matches(route: dict[str, Any], case: CommitteeCase) -> bool:
    """Category and value test of one route; ValueError or TypeError when the route is malformed."""
    categories = route.get("categories")
    if categories is not None:
        if not isinstance(categories, list):
            raise ValueError("categories must be a list or null")
        if case.category not in categories:
            return False
    lo, hi = _bound(route.get("min_ttc")), _bound(route.get("max_ttc"))
    inclusive = route.get("bounds_inclusive")
    value = case.estimated_ttc
    if lo is not None:
        lower_ok = inclusive["lower"]
        if not isinstance(lower_ok, bool):
            raise ValueError("bounds_inclusive.lower must be a boolean")
        if value < lo or (value == lo and not lower_ok):
            return False
    if hi is not None:
        upper_ok = inclusive["upper"]
        if not isinstance(upper_ok, bool):
            raise ValueError("bounds_inclusive.upper must be a boolean")
        if value > hi or (value == hi and not upper_ok):
            return False
    if not isinstance(route.get("committee"), str) or not route["committee"]:
        raise ValueError("route has no committee")
    return True


def route_committee(case: CommitteeCase, cat: Catalogue | None = None) -> RuleResult:
    """The committee competent for the case, or why none can be named.

    Outcomes: `routed` (every routing rule of the stage reads active and exactly one route matches; the result
    carries the article and version read) and `undetermined` with a reason: `no_routing_rule_for_stage`,
    `routing_rule_not_confirmed` (a rule of the stage is not active, or a route is malformed),
    `no_matching_route`, `ambiguous_routes`. An undetermined result reads to_confirm and carries no version."""
    cat = cat or get_catalogue()
    rules = [r for r in cat.committee_routing if isinstance(r, dict) and r.get("stage") == case.stage]
    rule_ids = [str(r.get("id")) for r in rules]
    candidates: list[str] = []
    article: str | None = None
    version: str | None = None
    value: str | None = None
    if not rules:
        outcome, reason = "undetermined", "no_routing_rule_for_stage"
    else:
        states = [citation_state(rule_id, cat) for rule_id in rule_ids]
        matched: list[tuple[str, dict[str, Any]]] = []
        try:
            if any(s.status != "active" for s in states):
                outcome, reason = "undetermined", "routing_rule_not_confirmed"
            else:
                for rule, rule_id in zip(rules, rule_ids):
                    routes = rule.get("routes")
                    if not isinstance(routes, list):
                        raise ValueError("routes must be a list")
                    matched += [(rule_id, r) for r in routes if _matches(r, case)]
                candidates = sorted({r["committee"] for _, r in matched})
                if not matched:
                    outcome, reason = "undetermined", "no_matching_route"
                elif len(matched) > 1:
                    outcome, reason = "undetermined", "ambiguous_routes"
                else:
                    outcome, reason, value = "routed", None, matched[0][1]["committee"]
                    state = next(s for s in states if s.rule_id == matched[0][0])
                    article, version = state.article, state.version
        except (ValueError, TypeError, KeyError, ArithmeticError):  # a malformed route: fail closed
            outcome, reason, value, candidates = "undetermined", "routing_rule_not_confirmed", None, []
    status = "active" if outcome == "routed" else "to_confirm"
    sources = sorted({str(r.get("source")) for r in rules if r.get("source")})
    return RuleResult(
        rule_id=ROUTING_ID, value=value, unit="committee",
        formula="the committee of the single route of the stage's routing rules whose categories hold the category "
                "and whose bounds hold the value TTC (inclusiveness per bound); none unless every rule of the stage "
                "is confirmed and exactly one route matches",
        inputs={"stage": case.stage, "category": case.category, "estimated_ttc": str(case.estimated_ttc)},
        source=" ; ".join(sources) or "catalogue committee_routing (no routing rule held)",
        kind="legal", status=status, flags=status_flags(status),
        details={"outcome": outcome, "reason": reason, "rules": rule_ids, "candidates": candidates,
                 "article": article, "version": version},
    )
