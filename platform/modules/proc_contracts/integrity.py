"""Integrity run: builds the anonymous inputs of the three integrity checks from the store and turns each
signal into an alert. Reads only; writes nothing. No model, no network. A signal is something for a person to
review, never an accusation. Inputs carry no bidder, awardee or title: only numbers, ids and months."""
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from modules.proc_contracts import plan_matching as pm
from modules.proc_contracts.contract import (
    Alert,
    IntegrityCoverage,
    IntegrityRun,
    PlanItem,
    TenderLot,
)
from modules.proc_rules import contract as rules
from modules.proc_rules.contract import IntegrityCheck, IntegritySignal

if TYPE_CHECKING:
    from modules.proc_contracts.service import Repository

SPLIT_ID = "integrity_split_purchase"

MILESTONES = {
    "article_50_min": "integrity_split_min",
    "article_50_max": "integrity_split_max",
    "max_offers": "integrity_single_offer",
    "min_ratio_to_estimate": "integrity_low_offer",
}
TITLES = {
    "integrity_split_min": "achats possiblement fractionnés sous le seuil minimal de l'article 50",
    "integrity_split_max": "achats possiblement fractionnés sous le seuil maximal de l'article 50",
    "integrity_single_offer": "une seule offre reçue",
    "integrity_low_offer": "offre anormalement basse par rapport à l'estimation",
}
AUDIENCE = ["director_general"]
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
KDT = Decimal(1000)


def _lot_label(lot: TenderLot) -> str:
    return f"AO {lot.n}, lot {lot.lot_index}" if lot.lot_index else f"AO {lot.n}"


def _money(value: float | None) -> Decimal | None:
    """A positive amount as Decimal, else None (a zero amount counts as missing)."""
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number.normalize() if number.is_finite() and number > 0 else None


def _estimate_tnd(item: PlanItem | None) -> Decimal | None:
    number = _money(item.estimated_cost_kdt) if item is not None else None
    return None if number is None else (number * KDT).normalize()


def _first_month(item: PlanItem) -> str | None:
    months = sorted(m for m in item.planned.values() if isinstance(m, str) and MONTH.fullmatch(m))
    return months[0] if months else None


def _components(items: list[PlanItem], floor: float) -> dict[str, str]:
    """Plan-line id -> id of its component: lines of one category linked by title similarity at or above the
    floor, transitively. The component's id is its lowest plan-line id, so the result is deterministic."""
    parent = {p.id: p.id for p in items}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    ordered = sorted(items, key=lambda p: p.id)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if pm.similarity(a.object, b.object) >= floor:
                ra, rb = find(a.id), find(b.id)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
    return {p.id: find(p.id) for p in items}


def _coverage(check: IntegrityCheck, subjects: int) -> IntegrityCoverage:
    reasons: dict[str, int] = {}
    for n in check.not_evaluated:
        reasons[n.reason] = reasons.get(n.reason, 0) + 1
    return IntegrityCoverage(rule_id=check.rule_id, kind=check.kind, status=check.status,
                             evaluated=subjects - sum(reasons.values()), signals=len(check.signals),
                             not_evaluated=dict(sorted(reasons.items())))


def _swap(check: IntegrityCheck, overrides: dict[str, tuple[str, str]]) -> None:
    """Replace the detector's reason by the builder's finer one, never a refusal of the rule itself.
    overrides: subject id -> (detector reason it refines, builder reason)."""
    for n in check.not_evaluated:
        wanted = overrides.get(n.subject_id)
        if wanted and n.reason == wanted[0]:
            n.reason = wanted[1]  # type: ignore[assignment]


# --- split purchase ----------------------------------------------------------------------------------
def _split(plan: list[PlanItem]) -> tuple[IntegrityCheck, IntegrityCoverage]:
    params = rules.integrity_parameters().get(SPLIT_ID) or {}
    by_kind = params.get("category_by_purchase_kind") or {}
    floor = float(params.get("same_nature_min_similarity", 1.0))
    months = {p.id: _first_month(p) for p in plan}
    multi_year = len({m[:4] for m in months.values() if m}) > 1

    category = {p.id: by_kind.get(pm.purchase_kind(p.object)) for p in plan}
    nature: dict[str, str] = {}
    for cat in {c for c in category.values() if c}:
        members = [p for p in plan if category[p.id] == cat]
        nature.update(_components(members, floor))

    purchases, undated = [], {}
    for p in sorted(plan, key=lambda p: p.id):
        estimate = _estimate_tnd(p)
        key = nature.get(p.id, p.id)
        month = months[p.id]
        if multi_year:
            if month is not None:
                key = f"{key}|{month[:4]}"
            elif estimate is not None:      # cannot be grouped by year: reported by the builder, never grouped
                estimate = None
                undated[p.id] = ("no_estimate", "no_planned_month")
        purchases.append(rules.IntegrityPurchase(
            id=p.id, n=p.n, ref_kind="plan_line", category=category[p.id], nature_key=key, estimate_ttc=estimate,
            planned_month=month, category_from_title=True))
    check = rules.split_purchase_check(purchases)
    _swap(check, undated)
    return check, _coverage(check, len(purchases))


# --- single offer ------------------------------------------------------------------------------------
def _single(lots: list[TenderLot], repo: "Repository") -> tuple[IntegrityCheck, IntegrityCoverage]:
    """Offers counted from the bids store. A lot with no bid row stays unknown, never zero: the store cannot
    tell "no offer received" from "offers not entered yet"."""
    counts = []
    for lot in lots:
        if lot.opening is None:
            continue
        bids = repo.list_bids(lot.id)
        counts.append(rules.OfferCount(lot_id=lot.id, n=lot.n, nature=lot.nature,
                                       offers_received=len(bids) if bids else None))
    check = rules.single_offer_check(counts)
    return check, _coverage(check, len(counts))


# --- abnormally low offer ----------------------------------------------------------------------------
def _low(lots: list[TenderLot], plan: list[PlanItem], repo: "Repository") -> tuple[IntegrityCheck, IntegrityCoverage]:
    """One subject per lot, offers read from the bids store. The plan estimate belongs to the tender, not to a
    lot: it is used only when the tender has a single lot, else the reason says it cannot be split."""
    from modules.proc_contracts import service

    report = service.match_plan(repo)
    tender_lines = {p.n: p for p in plan if p.kind == "tender"}
    lots_of: dict[int, list[TenderLot]] = {}
    for lot in lots:
        lots_of.setdefault(lot.n, []).append(lot)
    confirmed = [m for m in report.tenders if m.status == "confirmed" and m.decided_by_person and m.plan_n is not None]
    carried: dict[int, int] = {}
    for m in confirmed:
        carried[m.plan_n] = carried.get(m.plan_n, 0) + 1   # type: ignore[index]
    confirmed_n = {m.n for m in confirmed}

    amounts, overrides = [], {}
    for m in sorted(report.tenders, key=lambda m: m.n):
        group = sorted(lots_of.get(m.n, []), key=lambda x: (x.lot_index or 0, x.id))
        if not group:
            continue
        estimate = _estimate_tnd(tender_lines.get(m.plan_n)) if m.n in confirmed_n and m.plan_n is not None else None
        if estimate is not None and carried[m.plan_n] > 1:   # type: ignore[index]
            estimate = None
            for lot in group:
                overrides[lot.id] = ("no_confirmed_estimate", "estimate_shared")
        elif estimate is not None and len(group) > 1:
            estimate = None
            for lot in group:
                overrides[lot.id] = ("no_confirmed_estimate", "estimate_not_per_lot")
        for lot in group:
            offers: list[Decimal] = []
            if estimate is not None and lot.status == "unsuccessful":
                overrides[lot.id] = ("no_offer_amount", "lot_unsuccessful")
            else:
                offers = [b.amount_tnd for b in repo.list_bids(lot.id) if b.amount_tnd is not None]
            amounts.append(rules.OfferAmounts(subject_id=lot.id, n=lot.n, ref_kind="lot", estimate=estimate,
                                              offers=offers, offer_source="bids"))
    check = rules.abnormally_low_offer_check(amounts)
    _swap(check, overrides)
    return check, _coverage(check, len(amounts))


# --- alerts ------------------------------------------------------------------------------------------
def _alert(signal: IntegritySignal, as_of: date, labels: dict[str, str], extra_flags: list[str]) -> Alert:
    milestone = MILESTONES[signal.evidence.threshold_name]
    label = (f"Plan, ligne {signal.n}" if signal.ref_kind == "plan_line"
             else labels.get(signal.subject_id, f"AO {signal.n}"))
    due = signal.due_hint or as_of
    return Alert(
        lot_id=signal.subject_id, n=signal.n, lot_label=label, milestone=milestone, due=due,
        days_left=(due - as_of).days, level="reminder", rule_id=signal.rule_id, kind=signal.kind,
        rule_status=signal.status, source=signal.source, audience=list(AUDIENCE),
        message=(f"Signal d'intégrité à examiner : {TITLES[milestone]} ({label}). "
                 "Information interne, pas une accusation."),
        flags=sorted({*signal.flags, *extra_flags}), family="integrity", evidence=signal.evidence)


def integrity_run(as_of: date, repo: "Repository") -> IntegrityRun:
    """The integrity alerts of the day and what each rule could and could not evaluate (counts only)."""
    lots = repo.list_lots()
    plan = repo.list_plan()
    labels = {lot.id: _lot_label(lot) for lot in lots}

    split, split_cov = _split(plan)
    single, single_cov = _single(lots, repo)
    low, low_cov = _low(lots, plan, repo)

    alerts = [_alert(s, as_of, labels, ["estimate_basis_to_confirm"]) for s in split.signals]
    alerts += [_alert(s, as_of, labels, ["offer_count_to_confirm"]) for s in single.signals]
    alerts += [_alert(s, as_of, labels, ["amount_basis_to_confirm"]) for s in low.signals]
    alerts.sort(key=lambda a: (a.milestone, a.n, a.lot_id))
    return IntegrityRun(alerts=alerts, coverage=[split_cov, single_cov, low_cov])
