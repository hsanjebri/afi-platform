"""Which annual-plan line each tracked tender carries out (#52). Pure functions, no I/O.

A link is proposed only between a tracked tender and a plan line of the same purchase type (works,
supervision, study, supplies and services) and a compatible zone (#51). Candidates are ranked by the
similarity of the normalised titles, then by how close the amount is to the estimate, then by plan line
number. Lots of one tender are one tender. A relaunch ("للمرة الثانية"...) carries the same plan line as the
tender it relaunches. Consultations are not in the tracking table and are left out. A person confirms a
link once (`decide_plan_link`); the decision wins over any proposal and a new import does not ask again.
Nothing here is produced by a model: every score and every month gap is computed below.
"""
import math
import re
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from typing import Callable

# Plan steps that have a dated counterpart in the tracking table. The other plan steps
# (prepare_specifications, markets_commission_answer, publish_results, notify, start_works) have no date in
# AFI's tracking sheet, so no gap is computed for them.
PLAN_STEP_TO_TRACKED: dict[str, str] = {
    "publish": "tuneps_insertion",                       # published on TUNEPS
    "open_offers": "opening",                            # offers opened
    "purchasing_commission": "evaluation_report",        # evaluation report received
    "send_to_markets_commission": "commission_submission",   # file sent to the markets commission
}

# Type and zone already filter hard; similarity ranks what is left. On the 2026 table every proposal
# at or above 0.4 is right (the lowest are a fourth relaunch reworded, 0.444, and a pilot project, 0.573),
# and a person confirms each one anyway.
MIN_SIMILARITY = 0.4

_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ڤ": "ف", "ـ": None})
_DIACRITICS = re.compile(r"[ً-ْٰ]")
_RELAUNCH = re.compile(r"\(?\s*لل?مر[ةه]\s+\S+\s*\)?")
_PUNCTUATION = re.compile(r"[()\[\]«»\"'،,.;:!?/\\-]+")
_LETTER_DIGIT = re.compile(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])")
_LEADING_ZEROS = re.compile(r"\b0+(\d)")


def purchase_kind(object_text: str | None) -> str:
    """Same rule as the tracking importer's kind_of: supervision, study, works, supplies_services."""
    o = object_text or ""
    if "مهمة إدارة" in o:
        return "supervision"
    if o.startswith("دراسة") or "دراسة" in o[:12]:
        return "study"
    if "أشغال" in o or "إنجاز" in o or "انجاز" in o:
        return "works"
    return "supplies_services"


def normalise(text: str | None) -> str:
    """Letters unified (أإآ -> ا, ة -> ه, ى -> ي, ڤ -> ف), diacritics, tatweel, punctuation and relaunch
    markers removed, numbers split from words and stripped of leading zeros, spaces collapsed."""
    t = _DIACRITICS.sub("", (text or "").translate(_LETTERS))
    t = _RELAUNCH.sub(" ", t)
    t = _PUNCTUATION.sub(" ", t)
    t = _LETTER_DIGIT.sub(" ", t)
    t = _LEADING_ZEROS.sub(r"\1", t)
    return " ".join(t.split())


def zone_key(zone: str | None) -> tuple[str, str | None] | None:
    """(name, number) of a zone: its first word and first number after normalisation."""
    words = normalise(zone).split()
    if not words:
        return None
    name = words[0][2:] if words[0].startswith("ال") and len(words[0]) > 3 else words[0]
    number = next((w for w in words[1:] if w.isdigit()), None)
    return name, number


def zones_compatible(a: str | None, b: str | None) -> bool:
    """Both without a zone, or the same zone name with no conflicting number."""
    ka, kb = zone_key(a), zone_key(b)
    if ka is None or kb is None:
        return ka is None and kb is None
    if ka[0] != kb[0]:
        return False
    return ka[1] is None or kb[1] is None or ka[1] == kb[1]


def similarity(a: str | None, b: str | None) -> float:
    """Ratio of the normalised titles, 0 to 1, rounded to 3 decimals so ties are stable; 0 when either is empty."""
    na, nb = normalise(a), normalise(b)
    if not na or not nb:
        return 0.0
    return round(SequenceMatcher(None, na, nb, autojunk=False).ratio(), 3)


def same_purchase(a: str | None, b: str | None) -> bool:
    """Two tracked tenders for one purchase: identical titles once relaunch markers are removed."""
    return normalise(a) == normalise(b) != ""


def amount_gap(amount_tnd: float | None, estimate_kdt: float | None) -> float:
    """|log(amount / estimate)|; infinite when either is missing or not positive."""
    if not amount_tnd or not estimate_kdt or amount_tnd <= 0 or estimate_kdt <= 0:
        return math.inf
    return abs(math.log(amount_tnd / (estimate_kdt * 1000)))


def month_of(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m") if value else None


def months_between(planned: str | None, actual: str | None) -> int | None:
    """Actual month minus planned month (YYYY-MM), positive when late; None if either is missing."""
    if not planned or not actual:
        return None
    try:
        py, pm = (int(x) for x in planned.split("-")[:2])
        ay, am = (int(x) for x in actual.split("-")[:2])
    except ValueError:
        return None
    return (ay * 12 + am) - (py * 12 + pm)


@dataclass(frozen=True)
class Tracked:
    n: int
    object: str
    kind: str
    zone: str | None
    amount_tnd: float | None


@dataclass(frozen=True)
class Line:
    n: int
    object: str
    kind: str
    zone: str | None
    estimate_kdt: float | None


@dataclass(frozen=True)
class Proposal:
    tender: int
    plan: int | None
    score: float | None
    reason: str | None      # set when plan is None


def propose(tracked: list[Tracked], lines: list[Line], taken: dict[int, list[str]]) -> dict[int, Proposal]:
    """One proposal per tracked tender (plan None with a reason when none fits).

    `taken` maps a plan line to the objects of the tenders a person already linked to it (those tenders
    are not in `tracked`). A taken line is offered again only to a relaunch of a tender that holds it; two
    undecided tenders share a line only when one relaunches the other."""
    by_object = {t.n: t.object for t in tracked}
    holders: dict[int, list[str]] = {p: list(objects) for p, objects in taken.items()}

    pairs: list[tuple[float, float, int, int]] = []           # (-score, amount gap, plan, tender)
    reasons: dict[int, str] = {}
    for t in tracked:
        same_kind = [ln for ln in lines if ln.kind == t.kind]
        same_zone = [ln for ln in same_kind if zones_compatible(t.zone, ln.zone)]
        close = [(s, ln) for s, ln in ((similarity(t.object, ln.object), ln) for ln in same_zone)
                 if s >= MIN_SIMILARITY]
        if not same_kind:
            reasons[t.n] = "no_plan_line_of_this_kind"
        elif not same_zone:
            reasons[t.n] = "no_plan_line_in_this_zone"
        elif not close:
            reasons[t.n] = "titles_too_different"
        else:
            reasons[t.n] = "plan_line_taken"        # replaced below if a line is assigned
        for s, ln in close:
            pairs.append((-s, amount_gap(t.amount_tnd, ln.estimate_kdt), ln.n, t.n))

    assigned: dict[int, Proposal] = {}
    for neg_score, _gap, plan_n, tender_n in sorted(pairs):
        if tender_n in assigned:
            continue
        current = holders.get(plan_n, [])
        if current and not any(same_purchase(by_object[tender_n], o) for o in current):
            continue
        assigned[tender_n] = Proposal(tender_n, plan_n, -neg_score, None)
        holders.setdefault(plan_n, []).append(by_object[tender_n])
    for t in tracked:
        if t.n not in assigned:
            assigned[t.n] = Proposal(t.n, None, None, reasons[t.n])
    return assigned


# ---- a purchase not yet tracked (#161) --------------------------------------------
CLOSE_LINES_GAP = 0.05          # two lines this close to the best one: a person decides which one it is
_KINDS_OF_NATURE: dict[str, tuple[str, ...]] = {
    "works": ("works",), "studies": ("study",), "supplies": ("supplies_services",), "services": ("supplies_services",),
}


@dataclass(frozen=True)
class Lookup:
    status: str                 # found | not_found | to_decide | plan_not_loaded
    reason: str | None
    plan: int | None = None
    label: str | None = None
    score: float | None = None
    gap: float | None = None    # amount_gap in the units of `amount_gap`; None when no estimate or no plan estimate


def lookup(lines: list[Line], object_text: str, nature: str, estimate_ttc: float | None = None, *,
           scorer: Callable[[str | None, str | None], float] = similarity) -> Lookup:
    """Which plan line a purchase that is not tracked yet would carry out.

    1. no plan line at all: plan_not_loaded; 2. no line of a compatible purchase kind: not_found;
    3. best title similarity below MIN_SIMILARITY: not_found; 4. a second line within CLOSE_LINES_GAP of the best:
    to_decide (a person picks); 5. otherwise found. The similarity and the gap are computed here, never guessed."""
    if not lines:
        return Lookup("plan_not_loaded", "plan_empty")
    kinds = _KINDS_OF_NATURE.get(nature, ())
    same_kind = [ln for ln in lines if ln.kind in kinds]
    if not same_kind:
        return Lookup("not_found", "no_line_of_this_kind")
    ranked = sorted(((scorer(object_text, ln.object), amount_gap(estimate_ttc, ln.estimate_kdt), ln.n, ln)
                     for ln in same_kind), key=lambda r: (-r[0], r[1], r[2]))
    best_score, best_gap, _, best = ranked[0]
    if best_score < MIN_SIMILARITY:
        return Lookup("not_found", "below_similarity", score=best_score)
    gap = None if math.isinf(best_gap) else best_gap
    close = [r for r in ranked[1:] if r[0] >= MIN_SIMILARITY and round(best_score - r[0], 4) <= CLOSE_LINES_GAP]
    if close:
        return Lookup("to_decide", "several_close_lines", best.n, best.object, best_score, gap)
    return Lookup("found", "matched", best.n, best.object, best_score, gap)
