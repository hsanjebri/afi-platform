"""Rule calculations. Pure functions; every result carries value, formula, source and status."""
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from kernel.config import get_settings
from kernel.health import ModuleHealth
from kernel.results import RuleResult
from modules.proc_rules.adapters.yaml_catalogue import Catalogue, get_catalogue, normalize_status, status_flags
from modules.proc_rules.models import AlertPolicy, DeadlineRule, DeadlineType

PENALTY_CAP = Fraction(5, 100)  # "5% of the final contract amount excluding VAT" (AFI note)
MILLIME = Decimal("0.001")


def _as_date(d: date | datetime) -> date:
    return d.date() if isinstance(d, datetime) else d


def j120_milestones(opening: date | datetime, cat: Catalogue | None = None) -> RuleResult:
    rule = (cat or get_catalogue()).deadline("offer_validity_j120")
    status = normalize_status(rule["status"])
    offsets = {**rule["milestones"], "j120": rule["days"]}
    op = _as_date(opening)
    value = {k: op + timedelta(days=v) for k, v in sorted(offsets.items(), key=lambda kv: kv[1])}
    shown = ", ".join(f"{k}: {v}" for k, v in sorted(offsets.items(), key=lambda kv: kv[1]))
    return RuleResult(
        rule_id=rule["id"], value=value, unit="date",
        formula=f"opening + {{{shown}}} days (calendar)",
        inputs={"opening": op}, source=rule["source"], kind=rule["kind"], status=status,
        flags=status_flags(status) + ["validity_to_confirm_per_tender"],
        details={"legal_rule_id": "offer_validity_legal_120"},
    )


def _clean_text(x: object) -> str | None:
    s = None if x is None else str(x).strip()
    return s or None


def legal_offer_validity(opening: date | datetime, cat: Catalogue | None = None) -> RuleResult:
    """Opening + the catalogue's days for the legal rule. Always computed; a consumer must show
    the value to a user only when details["citable"] is true, and then with its article and version."""
    rule = (cat or get_catalogue()).deadline("offer_validity_legal_120")
    status = normalize_status(rule["status"])
    op = _as_date(opening)
    article = _clean_text(rule.get("article"))
    version = _clean_text(rule.get("version"))
    cited = article is not None and version is not None
    return RuleResult(
        rule_id=rule["id"], value=op + timedelta(days=rule["days"]), unit="date",
        formula=f"opening + {rule['days']} days (calendar)",
        inputs={"opening": op}, source=rule["source"], kind=rule["kind"], status=status,
        flags=status_flags(status) + ([] if cited else ["citation_missing"]),
        details={"article": article, "version": version, "citable": status == "active" and cited,
                 "contractual_rule_id": "offer_validity_j120"},
    )


def days_left(deadline: date | datetime, as_of: date, rule_id: str = "offer_validity_j120",
              cat: Catalogue | None = None) -> RuleResult:
    rule = (cat or get_catalogue()).deadline(rule_id)
    status = normalize_status(rule["status"])
    d = _as_date(deadline)
    return RuleResult(
        rule_id=rule_id, value=(d - as_of).days, unit="days",
        formula="deadline - as_of (calendar days); negative = passed",
        inputs={"deadline": d, "as_of": as_of}, source=rule["source"], kind=rule["kind"],
        status=status, flags=status_flags(status),
    )


def parse_rate(rate: str | float | Fraction) -> Fraction:
    try:
        r = rate if isinstance(rate, Fraction) else Fraction(str(rate).strip())
    except (ValueError, ZeroDivisionError) as e:
        raise ValueError(f"invalid daily_rate {rate!r}; expected e.g. '1/600'") from e
    if not 0 < r <= 1:
        raise ValueError("daily_rate must be in (0, 1], e.g. '1/600'")
    return r


def _money(x: Fraction) -> Decimal:
    return (Decimal(x.numerator) / Decimal(x.denominator)).quantize(MILLIME, ROUND_HALF_UP)


def late_penalty(amount_excl_vat: float | Decimal, daily_rate: str | float | Fraction,
                 days_late: int, final_amount_excl_vat: float | Decimal | None = None,
                 cat: Catalogue | None = None) -> RuleResult:
    rule = (cat or get_catalogue()).penalty
    if amount_excl_vat < 0 or (final_amount_excl_vat is not None and final_amount_excl_vat < 0):
        raise ValueError("amounts must be >= 0")
    if days_late < 0 or int(days_late) != days_late:
        raise ValueError("days_late must be a whole number >= 0")
    rate = parse_rate(daily_rate)
    amount = Fraction(str(amount_excl_vat))
    final = Fraction(str(final_amount_excl_vat)) if final_amount_excl_vat is not None else amount
    raw = amount * rate * int(days_late)
    cap = final * PENALTY_CAP
    capped = raw > cap
    status = normalize_status(rule["status"])
    flags = status_flags(status) + ["human_validation_required"]
    if final_amount_excl_vat is None:
        flags.append("final_amount_assumed_equal_to_amount")
    return RuleResult(
        rule_id="late_penalty", value=_money(min(raw, cap)), unit="TND",
        formula="min(amount_excl_vat x daily_rate x days_late, 5% x final_amount_excl_vat)",
        inputs={"amount_excl_vat": str(amount_excl_vat), "daily_rate": f"{rate.numerator}/{rate.denominator}",
                "days_late": int(days_late), "final_amount_excl_vat": str(final_amount_excl_vat)
                if final_amount_excl_vat is not None else None},
        source=rule["source"], kind="contractual", status=status, flags=flags,
        details={"uncapped": _money(raw), "cap": _money(cap), "capped": capped,
                 "applies_without_prior_notice": rule.get("applies_without_prior_notice", True)},
    )


def article_50_check(category: str, estimated_ttc: float, cat: Catalogue | None = None) -> RuleResult:
    """Where an estimated value (TTC) falls against the art. 50 simplified-procedure range.
    The category must be given explicitly: never deduced from a title."""
    th = (cat or get_catalogue()).thresholds
    cats = th["categories"]
    if category not in cats:
        raise ValueError(f"unknown category {category!r}; expected one of {sorted(cats)}")
    if estimated_ttc < 0:
        raise ValueError("estimated_ttc must be >= 0")
    lo, hi = cats[category]["min"], cats[category]["max"]
    # bounds treated as inclusive; inclusivity itself is to_confirm in the catalogue
    zone = "below_min" if estimated_ttc < lo else "above_max" if estimated_ttc > hi else "simplified_range"
    status = normalize_status(th["status"])
    flags = status_flags(status)
    details = {"min": lo, "max": hi, "bounds_inclusive": th.get("bounds_inclusive")}
    if estimated_ttc in (lo, hi):
        flags.append("at_boundary_inclusivity_to_confirm")
        details["zone_if_exclusive"] = "below_min" if estimated_ttc == lo else "above_max"
    return RuleResult(
        rule_id="article_50_thresholds", value=zone, unit="zone",
        formula="below_min if v < min; above_max if v > max; else simplified_range (v = estimated TTC)",
        inputs={"category": category, "estimated_ttc": estimated_ttc}, source=th["source"],
        kind="legal", status=status, flags=flags, details=details,
    )


def evaluation_target(sent_for_evaluation: date | datetime, as_of: date,
                      evaluation_report: date | datetime | None = None,
                      cat: Catalogue | None = None) -> RuleResult:
    """AFI internal 15-day target. Computed for information; inactive until AFI's DG note."""
    rule = (cat or get_catalogue()).deadline("evaluation_target")
    sent = _as_date(sent_for_evaluation)
    end = _as_date(evaluation_report) if evaluation_report else as_of
    status = normalize_status(rule["status"])
    elapsed = (end - sent).days
    return RuleResult(
        rule_id=rule["id"], value=sent + timedelta(days=rule["days"]), unit="date",
        formula="sent_for_evaluation + 15 days",
        inputs={"sent_for_evaluation": sent, "evaluation_report": evaluation_report, "as_of": as_of},
        source=rule["source"], kind=rule["kind"], status=status, flags=status_flags(status),
        details={"evaluation_days": elapsed, "over_target": elapsed > rule["days"]},
    )


ESCALATION_AFTER_DAYS = 5  # not in the catalogue: assumption, to confirm with AFI (spec section VI)


def alert_policy(cat: Catalogue | None = None) -> AlertPolicy:
    raw = (cat or get_catalogue()).alert_levels
    return AlertPolicy(reminder_days_before=raw["reminder_days_before"],
                       escalation_after_days=ESCALATION_AFTER_DAYS, levels=raw["levels"],
                       source="Catalogue alert_levels (spec section VI, internal parameters)")


def get_deadline(rule_id: str, cat: Catalogue | None = None) -> DeadlineRule:
    raw = (cat or get_catalogue()).deadline(rule_id)  # KeyError if unknown
    return DeadlineRule(id=raw["id"], kind=raw["kind"], source=raw["source"],
                        status=normalize_status(raw.get("status")), trigger=raw.get("trigger"),
                        days=raw.get("days"), day_type=raw.get("day_type"), rule=raw.get("rule"))


def alert_level(due: date | datetime, as_of: date, done: bool = False,
                deadline_type: DeadlineType = "deadline", policy: AlertPolicy | None = None) -> RuleResult:
    """Alert level for one deadline (internal parameters, not a legal deadline).
    d = due - as_of: reminder if 1 <= d <= R, due if d = 0, overdue if -E <= d < 0, escalation if d < -E.
    A checkpoint only gets reminder / due. A completed deadline gets no alert."""
    p = policy or alert_policy()
    d = (_as_date(due) - as_of).days
    if done or d > p.reminder_days_before:
        level = None
    elif d > 0:
        level = "reminder"
    elif d == 0:
        level = "due"
    elif deadline_type == "checkpoint":
        level = None
    elif d >= -p.escalation_after_days:
        level = "overdue"
    else:
        level = "escalation"
    return RuleResult(
        rule_id="alert_levels", value=level, unit="level",
        formula=(f"d = due - as_of; reminder 1 <= d <= {p.reminder_days_before}; due d = 0; "
                 f"overdue -{p.escalation_after_days} <= d < 0; escalation d < -{p.escalation_after_days}"
                 + ("; checkpoint: reminder/due only" if deadline_type == "checkpoint" else "")),
        inputs={"due": _as_date(due), "as_of": as_of, "done": done, "deadline_type": deadline_type},
        source=p.source, kind=p.kind, status=p.status,
        flags=["to_confirm", "escalation_after_days_assumed"], details={"days_left": d},
    )


def health(db_schema: str) -> ModuleHealth:
    try:
        cat = get_catalogue()
    except Exception as e:
        return ModuleHealth(module="proc_rules", status="down", db_schema=db_schema,
                            details={"error": type(e).__name__})
    statuses = [normalize_status(d.get("status")) for d in cat.deadlines.values()]
    return ModuleHealth(module="proc_rules", status="ok", db_schema=db_schema, details={
        "catalogue": get_settings().rules_path.name, "deadlines": len(statuses),
        "to_confirm": statuses.count("to_confirm"), "inactive": statuses.count("inactive")})
