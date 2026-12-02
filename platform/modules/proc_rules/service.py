"""Rule calculations. Pure functions; every result carries value, formula, source and status."""
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from kernel.config import get_settings
from kernel.health import ModuleHealth
from kernel.results import RuleResult
from modules.proc_rules.adapters.yaml_catalogue import (
    Catalogue, citation, get_catalogue, normalize_status, screening_problems, status_flags,
)
from modules.proc_rules.citations import CitationState, citation_state
from modules.proc_rules.adapters.holidays import HolidayCalendar, get_holidays
from modules.proc_rules.models import (
    PREPARATION_NATURES, AlertPolicy, DayType, DeadlineRule, DeadlineType, EvaluationScreening, PreparationDocument,
    Suspension,
)

PENALTY_CAP = Fraction(5, 100)  # "5% of the final contract amount excluding VAT" (AFI note)
MILLIME = Decimal("0.001")


def _as_date(d: date | datetime) -> date:
    return d.date() if isinstance(d, datetime) else d


def _state(rule_id: str, cat: Catalogue | None = None) -> CitationState:
    """Effective state of one rule (KeyError if unknown): a legal rule is never read from the YAML status alone."""
    return citation_state(rule_id, cat or get_catalogue())


def _cited(state: CitationState) -> dict[str, str | None]:
    """The article and version read; both None unless the rule reads active."""
    active = state.status == "active"
    return {"article": state.article if active else None, "version": state.version if active else None}


def j120_milestones(opening: date | datetime, cat: Catalogue | None = None) -> RuleResult:
    cat = cat or get_catalogue()
    rule = cat.deadline("offer_validity_j120")
    status = _state("offer_validity_j120", cat).status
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


def legal_offer_validity(opening: date | datetime, cat: Catalogue | None = None) -> RuleResult:
    """Opening + the catalogue's days for the legal rule. A consumer must show a legal date to a user only
    when details["citable"] is true, and then with its article and version. Only the confirmed `period`
    reading is citable: under `ceiling` the rule is cited but there is no legal date and no period wording."""
    cat = cat or get_catalogue()
    rule = cat.deadline("offer_validity_legal_120")
    state = _state("offer_validity_legal_120", cat)
    status = state.status
    active = status == "active"
    op = _as_date(opening)
    details = {**_cited(state), "reading": state.reading, "missing": list(state.missing),
               "contractual_rule_id": "offer_validity_j120"}
    flags = status_flags(status) + ([] if active else ["citation_missing"])
    citable = False
    if state.reading == "ceiling":
        value, formula = None, "ceiling on the validity set by the tender documents; no legal date"
        flags.append("legal_reading:ceiling")
    elif state.reading is None:
        value, formula = None, "reading of the rule (period or ceiling) not established; no legal date"
        flags.append("legal_reading_pending")
    else:  # period: an unconfirmed period still shows its arithmetic, never citable
        value, formula = op + timedelta(days=rule["days"]), f"opening + {rule['days']} days (calendar)"
        citable = active
        if citable:
            flags.append("legal_reading:period")
    return RuleResult(
        rule_id=rule["id"], value=value, unit="date", formula=formula,
        inputs={"opening": op}, source=rule["source"], kind=rule["kind"], status=status,
        flags=flags, details={**details, "citable": citable},
    )


def days_left(deadline: date | datetime, as_of: date, rule_id: str = "offer_validity_j120",
              cat: Catalogue | None = None) -> RuleResult:
    cat = cat or get_catalogue()
    rule = cat.deadline(rule_id)
    state = _state(rule_id, cat)
    status = state.status
    d = _as_date(deadline)
    return RuleResult(
        rule_id=rule_id, value=(d - as_of).days, unit="days",
        formula="deadline - as_of (calendar days); negative = passed",
        inputs={"deadline": d, "as_of": as_of}, source=rule["source"], kind=rule["kind"],
        status=status, flags=status_flags(status),
        details=_cited(state) if state.kind == "legal" else {},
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


def evaluation_target(sent_for_evaluation: date | datetime, as_of: date,
                      evaluation_report: date | datetime | None = None,
                      cat: Catalogue | None = None) -> RuleResult:
    """AFI internal 15-day target. Computed for information; inactive until AFI's DG note."""
    cat = cat or get_catalogue()
    rule = cat.deadline("evaluation_target")
    sent = _as_date(sent_for_evaluation)
    end = _as_date(evaluation_report) if evaluation_report else as_of
    status = _state("evaluation_target", cat).status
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
    cat = cat or get_catalogue()
    raw = cat.deadline(rule_id)  # KeyError if unknown
    state = _state(rule_id, cat)
    cited = _cited(state) if state.kind == "legal" else {}
    return DeadlineRule(id=raw["id"], kind=raw["kind"], source=raw["source"], status=state.status,
                        trigger=raw.get("trigger"), days=raw.get("days"), day_type=raw.get("day_type"),
                        rule=raw.get("rule"), **cited)


def rules_for_trigger(trigger: str, cat: Catalogue | None = None) -> list[DeadlineRule]:
    """Every catalogue deadline started by this trigger name, in catalogue order; [] when none matches."""
    cat = cat or get_catalogue()
    if not trigger:
        return []
    return [get_deadline(rule_id, cat) for rule_id, raw in cat.deadlines.items() if raw.get("trigger") == trigger]


# ---- deadline counting: calendar and working days, holidays, suspensions (#46, #79) ----
def is_working_day(d: date | datetime, holidays: HolidayCalendar | None = None) -> bool:
    """Monday to Friday, except Tunisian public holidays (holidays_tn.yaml, to_confirm)."""
    return (holidays or get_holidays()).is_working_day(_as_date(d))


def add_days(start: date | datetime, days: int, day_type: DayType = "calendar",
             suspensions: list[Suspension] | tuple = (), holidays: HolidayCalendar | None = None) -> RuleResult:
    """The date `days` days after `start` (before it when negative), the start day not counted.
    Working days skip weekends and public holidays. A suspension that counts (dated document and
    validator) stops the clock for each of its days; suspensions apply to deadlines that run forward."""
    cal = holidays or get_holidays()
    start_d = _as_date(start)
    step = 1 if days >= 0 else -1
    counted_susp = [s for s in suspensions if s.counts]
    flags: list[str] = []
    if any(not s.counts for s in suspensions):
        flags.append("suspension_ignored_no_validated_document")
    if counted_susp and days < 0:
        flags.append("suspension_not_applied_backwards")
    d, counted, suspended, estimated = start_d, 0, 0, set()
    while counted < abs(days):
        d += timedelta(days=step)
        if days > 0 and any(s.start <= d <= s.end for s in counted_susp):
            suspended += 1
            continue
        if day_type == "working":
            h = cal.holiday(d)
            if h and h[1]:
                estimated.add(d.isoformat())
            if d.weekday() in cal.weekend or h:
                continue
        counted += 1
    if day_type == "working":
        if cal.status != "active":
            flags.append("holidays_to_confirm")
        if estimated:
            flags.append("estimated_holiday_in_window")
        flags += [f"holidays_unknown_for_year:{y}" for y in range(min(start_d, d).year, max(start_d, d).year + 1)
                  if not cal.covers(y)]
    elif d != start_d and not cal.is_working_day(d):
        flags.append("deadline_on_closed_day")   # informational: no roll-forward rule in the catalogue
    if suspended:
        flags.append(f"suspension_days:{suspended}")
    return RuleResult(
        rule_id="day_count", value=d, unit="date",
        formula=(f"start {'+' if days >= 0 else '-'} {abs(days)} {day_type} days (start day not counted)"
                 + ("; weekends and public holidays skipped" if day_type == "working" else "")
                 + ("; validated suspension days added" if suspended else "")),
        inputs={"start": start_d, "days": days, "day_type": day_type,
                "suspensions": [s.model_dump(mode="json") for s in suspensions]},
        source=cal.source if day_type == "working" else "Calendrier",
        kind="internal", status="to_confirm" if day_type == "working" and cal.status != "active" else "active",
        flags=flags, details={"suspended_days": suspended, "estimated_holidays": sorted(estimated)},
    )


def deadline_for(rule_id: str, trigger: date | datetime, suspensions: list[Suspension] | tuple = (),
                 special_case: bool = False, cat: Catalogue | None = None,
                 holidays: HolidayCalendar | None = None) -> RuleResult:
    """Deadline of a catalogue rule from its trigger date, in the rule's own day type (#79).
    Rules without a uniform period (days: null) return value None with flag no_uniform_period."""
    catalogue = cat or get_catalogue()
    raw = catalogue.deadline(rule_id)                      # KeyError if unknown
    rule = get_deadline(rule_id, catalogue)
    state = _state(rule_id, catalogue)
    status = rule.status
    legal = state.kind == "legal"
    cited = _cited(state) if legal else {}
    base = dict(rule_id=rule.id, unit="date", source=rule.source, kind=rule.kind,
                inputs={"trigger": _as_date(trigger), "special_case": special_case})
    if legal and state.reading == "ceiling":
        return RuleResult(**base, value=None, status=status,
                          formula="ceiling on the period set by the tender documents; no legal date",
                          flags=status_flags(status) + ["legal_ceiling_no_date"], details=dict(cited))
    if legal and "reading" in raw and state.reading is None:  # reading pending or invalid: not known to be a period
        return RuleResult(**base, value=None, status=status,
                          formula="reading of the rule (period or ceiling) not established; no legal date",
                          flags=status_flags(status) + ["legal_reading_pending"], details=dict(cited))
    days = raw.get("special_case_days") if special_case else rule.days
    if days is None:
        return RuleResult(**base, value=None, status=status,
                          formula=f"no uniform period: {rule.rule or 'set case by case'}",
                          flags=status_flags(status) + ["no_uniform_period"], details=dict(cited))
    day_type: DayType = rule.day_type or "calendar"
    counted = add_days(trigger, days, day_type, suspensions, holidays)
    flags = status_flags(status) + counted.flags + ([] if rule.day_type else ["day_type_unspecified"])
    if counted.status == "to_confirm" and status == "active":
        status = "to_confirm"                                # holidays are not confirmed yet
    return RuleResult(**base, value=counted.value, status=status,
                      formula=f"{rule.trigger or 'trigger'} {counted.formula.removeprefix('start ')}",
                      flags=sorted(set(flags)),
                      details={"days": days, "day_type": day_type, **counted.details, **cited})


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


def preparation_documents(nature: str, cat: Catalogue | None = None) -> list[PreparationDocument]:
    """The documents to prepare for a tender of this nature, in catalogue order; ValueError for an unknown nature.

    A document carries its article and version only when both are filled and the catalogue declares it active;
    otherwise its flags hold "to_confirm" (nothing is invented)."""
    if nature not in PREPARATION_NATURES:
        raise ValueError(f"unknown nature: {nature!r}")
    cat = cat or get_catalogue()
    section = cat.preparation_documents
    documents: list[PreparationDocument] = []
    for item in section.get("documents") or []:
        if nature not in item["natures"]:
            continue
        _, article = citation(item)
        version = item.get("citation", {}).get("version")
        version = str(version).strip() or None if isinstance(version, (str, int)) else None
        status = normalize_status(item.get("status", section.get("status")))
        confirmed = status == "active" and article is not None and version is not None
        documents.append(PreparationDocument(
            doc=item["doc"], natures=list(item["natures"]), article=article, version=version,
            kind=item.get("kind", section.get("kind", "recommendation")), status=status,
            flags=[] if confirmed else ["to_confirm"]))
    return documents


def evaluation_screening(cat: Catalogue | None = None) -> EvaluationScreening:
    """The offer-screening parameters; ValueError when the section is missing or invalid (no invented defaults).

    The article and version are returned only when both are filled and the rule is active; otherwise None with
    "to_confirm" in the flags (and "inactive" when the rule is inactive)."""
    cat = cat or get_catalogue()
    section = cat.evaluation_screening
    problems = screening_problems(section) if section else ["evaluation_screening: section is missing"]
    if problems:
        raise ValueError("; ".join(problems))
    _, article = citation(section)
    version = section.get("citation", {}).get("version")
    version = str(version).strip() or None if isinstance(version, (str, int)) else None
    status = normalize_status(section.get("status"))
    confirmed = status == "active" and article is not None and version is not None
    flags = [] if confirmed else ["to_confirm"]
    if status == "inactive":
        flags.append("inactive")
    return EvaluationScreening(
        rule_id=str(section.get("id", "evaluation_screening")), low_ratio=Decimal(str(section["low_ratio"])),
        high_ratio=Decimal(str(section["high_ratio"])), min_offers=section["min_offers"], kind=section["kind"],
        status=status, article=article if confirmed else None, version=version if confirmed else None, flags=flags)


def health(db_schema: str) -> ModuleHealth:
    try:
        cat = get_catalogue()
    except Exception as e:
        return ModuleHealth(module="proc_rules", status="down", db_schema=db_schema,
                            details={"error": type(e).__name__})
    statuses = []
    for rule_id in cat.deadlines:
        try:
            statuses.append(_state(rule_id, cat).status)
        except Exception:  # noqa: BLE001 - health never raises; an unreadable rule counts as to_confirm
            statuses.append("to_confirm")
    return ModuleHealth(module="proc_rules", status="ok", db_schema=db_schema, details={
        "catalogue": get_settings().rules_path.name, "deadlines": len(statuses),
        "to_confirm": statuses.count("to_confirm"), "inactive": statuses.count("inactive")})
