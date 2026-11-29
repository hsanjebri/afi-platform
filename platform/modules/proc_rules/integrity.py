"""Integrity signals: purchases split under an article 50 threshold, a single offer, an abnormally low offer.

Pure functions of anonymous inputs and the catalogue: no model, no I/O, no name. A signal is something for a
person to review, never an accusation; the rules are recommendations (to confirm), not legal rules. Amounts are
`Decimal`; every formula and sentence is written here, never by a model. An entry that fails
`integrity_entry_problems` evaluates nothing."""
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from kernel.results import RuleKind, RuleStatus
from modules.proc_rules.adapters.yaml_catalogue import (
    ARTICLE_50_ID, INTEGRITY_PARAMETERS, Catalogue, get_catalogue, integrity_entry_problems, status_flags,
)
from modules.proc_rules.citations import citation_state
from modules.proc_rules.procedure import ON_BOUND, _amount, article_50_check

SPLIT_ID = "integrity_split_purchase"
SINGLE_OFFER_ID = "integrity_single_offer"
LOW_OFFER_ID = "integrity_abnormally_low_offer"

RefKind = Literal["plan_line", "lot"]
Signal = Literal["split_purchase", "single_offer", "abnormally_low_offer"]
ThresholdName = Literal["article_50_min", "article_50_max", "max_offers", "min_ratio_to_estimate"]
OfferSource = Literal["contract_amount", "bids"]
Reason = Literal["rule_inactive", "category_unknown", "no_estimate", "offer_count_unknown", "procedure_unknown",
                 "not_competitive", "no_offer_amount", "no_confirmed_estimate", "estimate_shared",
                 "estimate_not_per_lot", "lot_unsuccessful", "no_planned_month", "rule_invalid"]


class _Anonymous(BaseModel):
    """Inputs carry no bidder, awardee, title or person: an unknown field is refused."""
    model_config = ConfigDict(extra="forbid")


class IntegrityPurchase(_Anonymous):
    id: str
    n: int
    ref_kind: RefKind
    category: str | None = None
    nature_key: str
    estimate_ttc: Decimal | None = None
    planned_month: str | None = None
    category_from_title: bool = False


class OfferCount(_Anonymous):
    lot_id: str
    n: int
    nature: str | None = None
    offers_received: int | None = Field(default=None, ge=0)


class OfferAmounts(_Anonymous):
    subject_id: str
    n: int
    ref_kind: RefKind
    estimate: Decimal | None = None
    offers: list[Decimal] = Field(default_factory=list)
    offer_source: OfferSource = "contract_amount"


class IntegrityMember(_Anonymous):
    ref: str
    ref_kind: RefKind
    n: int
    amount: str | None = None


class IntegrityEvidence(_Anonymous):
    signal: Signal
    threshold_name: ThresholdName
    threshold_value: str
    compared_value: str
    category: str | None = None
    members: list[IntegrityMember] = Field(default_factory=list)
    estimate: str | None = None
    offer_source: str | None = None
    threshold_rule_id: str | None = None
    article: str | None = None
    version: str | None = None
    formula: str


class IntegritySignal(_Anonymous):
    rule_id: str
    kind: RuleKind
    status: RuleStatus
    source: str
    flags: list[str] = Field(default_factory=list)
    subject_id: str
    n: int
    ref_kind: RefKind
    due_hint: date | None = None
    evidence: IntegrityEvidence


class NotEvaluated(_Anonymous):
    rule_id: str
    subject_id: str
    reason: Reason


class IntegrityCheck(_Anonymous):
    rule_id: str
    kind: RuleKind
    status: RuleStatus
    signals: list[IntegritySignal] = Field(default_factory=list)
    not_evaluated: list[NotEvaluated] = Field(default_factory=list)


_RANK = {"active": 0, "to_confirm": 1, "inactive": 2}


class _Rule:
    """One integrity entry read from the catalogue: its parameters and effective status, or why it cannot run."""

    def __init__(self, rule_id: str, cat: Catalogue):
        self.rule_id = rule_id
        entry = cat.integrity.get(rule_id)
        self.valid = entry is not None and not integrity_entry_problems(entry)
        self.kind: RuleKind = "recommendation"
        self.status: RuleStatus = "to_confirm"
        self.source = ""
        self.params: dict[str, Any] = {}
        if entry is None or not self.valid:
            self.valid = False
            return
        try:
            state = citation_state(rule_id, cat)
        except Exception:  # noqa: BLE001  any failure reads invalid, never active
            self.valid = False
            return
        self.kind = entry["kind"]
        self.status = state.status
        self.source = str(entry.get("source") or "")
        self.params = {name: entry[name] for name in INTEGRITY_PARAMETERS[rule_id]}

    def refuses(self) -> Reason | None:
        if not self.valid:
            return "rule_invalid"
        return "rule_inactive" if self.status == "inactive" else None

    def check(self, subjects: list[str], reason: Reason | None = None) -> IntegrityCheck:
        """An empty check where every subject is reported with the reason."""
        reason = reason or self.refuses()
        return IntegrityCheck(rule_id=self.rule_id, kind=self.kind, status=self.status,
                              not_evaluated=[NotEvaluated(rule_id=self.rule_id, subject_id=s, reason=reason)
                                             for s in subjects] if reason else [])

    def signal(self, flags: list[str], status: RuleStatus, **fields: Any) -> IntegritySignal:
        return IntegritySignal(rule_id=self.rule_id, kind=self.kind, status=status, source=self.source,
                               flags=_unique([*status_flags(status), *flags]), **fields)


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _usable(value: Decimal | None) -> Decimal | None:
    """The amount when it is a positive finite number, else None (a zero estimate counts as missing)."""
    if value is None:
        return None
    try:
        number = _amount(value)
    except ValueError:
        return None
    return number if number > 0 else None


def _month_start(month: str | None) -> date | None:
    try:
        year, mon = (month or "").split("-")
        return date(int(year), int(mon), 1)
    except ValueError:
        return None


def integrity_parameters(cat: Catalogue | None = None) -> dict[str, dict[str, Any]]:
    """The parameters of each integrity rule, by rule id; an entry that fails its validation gives {}."""
    cat = cat or get_catalogue()
    out: dict[str, dict[str, Any]] = {}
    for rule_id, names in INTEGRITY_PARAMETERS.items():
        entry = cat.integrity.get(rule_id)
        out[rule_id] = {} if entry is None or integrity_entry_problems(entry) else {n: entry[n] for n in names}
    return out


# --- split purchase ----------------------------------------------------------------------------------
def _fmt(value: Decimal) -> str:
    return format(value, "f")


def split_purchase_check(purchases: list[IntegrityPurchase], cat: Catalogue | None = None) -> IntegrityCheck:
    """Purchases of one category and nature whose sum crosses an article 50 threshold that each stays under."""
    cat = cat or get_catalogue()
    rule = _Rule(SPLIT_ID, cat)
    ids = [p.id for p in purchases]
    if reason := rule.refuses():
        return rule.check(ids, reason)
    try:
        threshold_id = cat.thresholds.get("id", ARTICLE_50_ID)
        art50 = citation_state(threshold_id, cat)
        categories = cat.thresholds["categories"]
        bounds = {c: (Decimal(str(v["min"])), Decimal(str(v["max"]))) for c, v in categories.items()}
    except Exception:  # noqa: BLE001  article 50 unreadable: the split rule cannot run
        return rule.check(ids, "rule_invalid")
    if art50.status == "inactive":
        return rule.check(ids, "rule_inactive")
    status: RuleStatus = max(rule.status, art50.status, key=_RANK.__getitem__)
    cited = art50.status == "active"
    min_members = rule.params["min_members"]

    check = rule.check([])
    groups: dict[tuple[str, str], list[tuple[IntegrityPurchase, Decimal]]] = {}
    for p in purchases:
        estimate = _usable(p.estimate_ttc)
        if p.category is None or p.category not in bounds:
            check.not_evaluated.append(NotEvaluated(rule_id=rule.rule_id, subject_id=p.id, reason="category_unknown"))
        elif estimate is None:
            check.not_evaluated.append(NotEvaluated(rule_id=rule.rule_id, subject_id=p.id, reason="no_estimate"))
        else:
            groups.setdefault((p.category, p.nature_key), []).append((p, estimate))

    for (category, _nature), rows in sorted(groups.items()):
        lo, hi = bounds[category]
        found: list[tuple[str, Decimal, list[tuple[IntegrityPurchase, Decimal]], Decimal, list[str]]] = []
        for name, limit in (("article_50_max", hi), ("article_50_min", lo)):
            members = [(p, e) for p, e in rows if e < limit]
            if len(members) < min_members:
                continue
            total = sum((e for _, e in members), Decimal(0))
            zone = article_50_check(category, total, cat).value
            on_limit = zone == ON_BOUND and total == limit
            crosses = (zone == "above_max" or on_limit) if name == "article_50_max" else zone != "below_min"
            if crosses:
                found.append((name, limit, members, total, ["at_boundary_inclusivity_to_confirm"] if on_limit else []))
        if any(f[0] == "article_50_max" for f in found):
            found = [f for f in found if f[0] == "article_50_max"]
        for name, limit, members, total, flags in found:
            anchor = min((p for p, _ in members),
                         key=lambda p: (p.planned_month is None, p.planned_month or "", p.n))
            if any(p.category_from_title for p, _ in members):
                flags = [*flags, "category_from_title"]
            side = "minimum" if name == "article_50_min" else "maximum"
            check.signals.append(rule.signal(
                flags, status, subject_id=anchor.id, n=anchor.n, ref_kind=anchor.ref_kind,
                due_hint=_month_start(anchor.planned_month),
                evidence=IntegrityEvidence(
                    signal="split_purchase", threshold_name=name, threshold_value=_fmt(limit),
                    compared_value=_fmt(total), category=category,
                    members=[IntegrityMember(ref=p.id, ref_kind=p.ref_kind, n=p.n, amount=_fmt(e))
                             for p, e in sorted(members, key=lambda m: (m[0].planned_month is None,
                                                                        m[0].planned_month or "", m[0].n))],
                    threshold_rule_id=threshold_id,
                    article=art50.article if cited else None, version=art50.version if cited else None,
                    formula=f"Somme des {len(members)} achats de même catégorie et de même nature, chacun "
                            f"sous le seuil {side} de l'article 50 : {_fmt(total)} pour un seuil de {_fmt(limit)}.")))
    return check


# --- single offer ------------------------------------------------------------------------------------
def single_offer_check(counts: list[OfferCount], cat: Catalogue | None = None) -> IntegrityCheck:
    """A competitive lot that received exactly one offer (zero is an unsuccessful call, not a signal)."""
    cat = cat or get_catalogue()
    rule = _Rule(SINGLE_OFFER_ID, cat)
    if reason := rule.refuses():
        return rule.check([c.lot_id for c in counts], reason)
    check = rule.check([])
    for c in counts:
        reason = ("procedure_unknown" if c.nature is None
                  else "not_competitive" if c.nature not in rule.params["competitive_natures"]
                  else "offer_count_unknown" if c.offers_received is None else None)
        if reason:
            check.not_evaluated.append(NotEvaluated(rule_id=rule.rule_id, subject_id=c.lot_id, reason=reason))
        elif c.offers_received == rule.params["max_offers"]:
            check.signals.append(rule.signal(
                [], rule.status, subject_id=c.lot_id, n=c.n, ref_kind="lot",
                evidence=IntegrityEvidence(
                    signal="single_offer", threshold_name="max_offers",
                    threshold_value=str(rule.params["max_offers"]), compared_value=str(c.offers_received),
                    members=[IntegrityMember(ref=c.lot_id, ref_kind="lot", n=c.n)],
                    formula=f"Appel d'offres concurrentiel ayant reçu {c.offers_received} offre(s) "
                            f"pour un maximum signalé de {rule.params['max_offers']}.")))
    return check


# --- abnormally low offer ----------------------------------------------------------------------------
def abnormally_low_offer_check(amounts: list[OfferAmounts], cat: Catalogue | None = None) -> IntegrityCheck:
    """Offers strictly below the estimate times the ratio; one signal per subject, on the lowest offer."""
    cat = cat or get_catalogue()
    rule = _Rule(LOW_OFFER_ID, cat)
    if reason := rule.refuses():
        return rule.check([a.subject_id for a in amounts], reason)
    ratio = Decimal(str(rule.params["min_ratio_to_estimate"]))
    check = rule.check([])
    for a in amounts:
        estimate = _usable(a.estimate)
        offers = [o for o in (_usable(x) for x in a.offers) if o is not None]
        if estimate is None:
            check.not_evaluated.append(
                NotEvaluated(rule_id=rule.rule_id, subject_id=a.subject_id, reason="no_confirmed_estimate"))
            continue
        if not offers:
            check.not_evaluated.append(
                NotEvaluated(rule_id=rule.rule_id, subject_id=a.subject_id, reason="no_offer_amount"))
            continue
        limit = estimate * ratio
        below = [o for o in offers if o < limit]
        if not below:
            continue
        lowest = min(below)
        check.signals.append(rule.signal(
            [], rule.status, subject_id=a.subject_id, n=a.n, ref_kind=a.ref_kind,
            evidence=IntegrityEvidence(
                signal="abnormally_low_offer", threshold_name="min_ratio_to_estimate",
                threshold_value=_fmt(limit), compared_value=_fmt(lowest), estimate=_fmt(estimate),
                offer_source=a.offer_source,
                members=[IntegrityMember(ref=a.subject_id, ref_kind=a.ref_kind, n=a.n, amount=_fmt(lowest))],
                formula=f"{len(below)} offre(s) sur {len(offers)} sous {_fmt(ratio)} fois l'estimation "
                        f"({_fmt(estimate)}), soit sous {_fmt(limit)} ; la plus basse vaut {_fmt(lowest)}.")))
    return check
