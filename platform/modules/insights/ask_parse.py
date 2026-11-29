"""Deterministic reading of a question: every token must be consumed, or the question is not answered. Pure, no model."""
import re
from dataclasses import dataclass
from datetime import date

from modules.insights import ask_catalogue, ask_vocab
from modules.insights.ask_text import Token, tokens
from modules.insights.contract import MetricId, StageStep, ZoneRef

MAX_SKIPPED = 3          # function words allowed inside one phrase
_YEAR = re.compile(r"^(19|20)\d\d$")


@dataclass(frozen=True)
class Vocabulary:
    governorates: tuple[tuple[tuple[str, ...], int], ...]   # (term, code)
    zones: tuple[tuple[tuple[str, ...], ZoneRef], ...]      # (term, zone); a term may repeat
    procedures: tuple[tuple[tuple[str, ...], str], ...]     # (term, nature value)


@dataclass(frozen=True)
class Parsed:
    metrics: frozenset[MetricId]
    governorates: frozenset[int]
    zone_terms: tuple[tuple[ZoneRef, ...], ...]  # per matched zone span, every ZoneRef it names
    procedures: frozenset[str]
    steps: frozenset[StageStep]
    periods: frozenset[tuple[str, str]]       # (start, end) YYYY-MM
    leftovers: tuple[str, ...]                # unconsumed tokens, as written
    leftovers_after_place_word: bool          # every leftover follows a place word
    ambiguous: tuple[str, ...]                # candidate labels of a span matching two entries
    negations: tuple[str, ...]                # negation or exclusion words found, as written


@dataclass
class _Cand:
    kind: str                    # metric, noun, noop, gov, zone, proc, step, period, kw
    key: tuple                   # identity: two candidates with the same key are one entry
    payload: object
    matched: list[int]           # token indexes of the phrase words
    end: int                     # index after the last consumed token (skipped function words included)
    rank: int                    # sum of variant positions: as written is 0


def _variants(tok: Token) -> tuple[str, ...]:
    """Token variants without the form where only ف was stripped from في (e.g. يصفاقس)."""
    f = tok.folded
    if f.startswith("في") and len(f) - 2 >= 2:
        return tuple(v for v in tok.variants if v != f[1:])
    return tok.variants


def _year(variants: tuple[str, ...]) -> str | None:
    return next((v for v in variants if _YEAR.match(v)), None)


def _label(kind: str, name: str) -> str:
    return f"{name} ({kind})"


class _Reader:
    def __init__(self, question: str, vocab: Vocabulary, as_of: date) -> None:
        self.toks = tokens(question)
        self.vs = [_variants(t) for t in self.toks]
        self.vocab = vocab
        self.as_of = as_of
        self.terms = self._terms()

    def _terms(self) -> list[tuple[str, tuple, object, tuple[str, ...], bool]]:
        out: list[tuple[str, tuple, object, tuple[str, ...], bool]] = []
        for mid, phrases in ask_catalogue.PHRASES.items():
            out += [("metric", ("metric", mid), mid, p, True) for p in phrases]
        out += [("noun", ("noun",), None, p, True) for p in ask_catalogue.TENDER_NOUNS]
        out += [("noop", ("noop",), None, p, False) for p in ask_vocab.NOOP_PHRASES]
        for step, phrases in ask_vocab.STEP_PHRASES.items():
            out += [("step", ("step", step), step, p, True) for p in phrases]
        out += [("kw", ("kw", "zone"), "zone", p, False) for p in ask_vocab.ZONE_KEYWORDS]
        out += [("kw", ("kw", "gov"), "gov", p, False) for p in ask_vocab.GOVERNORATE_KEYWORDS]
        out += [("kw", ("kw", "place"), "place", p, False) for p in ask_vocab.NEUTRAL_PLACE_KEYWORDS]
        out += [("gov", ("gov", code), code, p, False) for p, code in self.vocab.governorates]
        out += [("zone", ("zone", ref.zone), ref, p, False) for p, ref in self.vocab.zones]
        out += [("proc", ("proc", value), value, p, False) for p, value in self.vocab.procedures]
        out += [("period", ("period", "year"), "year", p, False) for p in ask_vocab.PERIOD_THIS_YEAR]
        out += [("period", ("period", "month"), "month", p, False) for p in ask_vocab.PERIOD_THIS_MONTH]
        return [t for t in out if t[3]]

    def is_function_word(self, i: int) -> bool:
        f = self.toks[i].folded
        if i == 0 and f == ask_vocab.FIRST_WORD_ONLY:
            return True
        if f in ask_vocab.FUNCTION_WORDS:
            return True
        return len(f) > 2 and f[0] in "وف" and f[1:] in ask_vocab.FUNCTION_WORDS

    def _match(self, i: int, words: tuple[str, ...], skip: bool) -> tuple[list[int], int, int] | None:
        j, rank, matched = i, 0, []
        for n, word in enumerate(words):
            if n > 0 and skip:
                skipped = 0
                while (j < len(self.toks) and word not in self.vs[j] and self.is_function_word(j)
                       and skipped < MAX_SKIPPED):
                    j += 1
                    skipped += 1
            if j >= len(self.toks) or word not in self.vs[j]:
                return None
            rank += self.vs[j].index(word)
            matched.append(j)
            j += 1
        return matched, j, rank

    def _period_ranges(self, i: int) -> list[_Cand]:
        """A four-digit year, or a month name with an optional year after it (as_of's year otherwise)."""
        out: list[_Cand] = []
        year = _year(self.vs[i])
        if year:
            pay = (f"{year}-01", f"{year}-12")
            out.append(_Cand("period", ("period", pay), pay, [i], i + 1, 0))
        following = _year(self.vs[i + 1]) if i + 1 < len(self.toks) else None
        for number, names in ask_vocab.MONTHS.items():
            for name in names:
                if name not in self.vs[i]:
                    continue
                rank = self.vs[i].index(name)
                pay = _month(self.as_of.year, number)
                out.append(_Cand("period", ("period", pay), pay, [i], i + 1, rank))
                if following:
                    pay = _month(int(following), number)
                    out.append(_Cand("period", ("period", pay), pay, [i, i + 1], i + 2, rank))
        return out

    def candidates(self, i: int) -> list[_Cand]:
        out = self._period_ranges(i)
        for kind, key, payload, words, skip in self.terms:
            hit = self._match(i, words, skip)
            if hit is None:
                continue
            matched, end, rank = hit
            if kind == "period":
                payload = ((f"{self.as_of.year}-01", f"{self.as_of.year}-12") if payload == "year"
                           else _month(self.as_of.year, self.as_of.month))
                key = ("period", payload)
            out.append(_Cand(kind, key, payload, matched, end, rank))
        return out


def _month(year: int, month: int) -> tuple[str, str]:
    ym = f"{year:04d}-{month:02d}"
    return ym, ym


def _choose(cands: list[_Cand], i: int, pending: str | None) -> tuple[list[_Cand], bool]:
    top = max(c.end for c in cands)
    best = [c for c in cands if c.end == top]
    if pending in ("zone", "gov"):
        wanted = [c for c in best if c.kind == pending]
        if wanted and len(wanted) != len(best):
            best = wanted
    low = min(c.rank for c in best)
    best = [c for c in best if c.rank == low]
    return best, len({c.key for c in best}) > 1


def _candidate_label(c: _Cand, vocab_names: dict[int, str]) -> str:
    if c.kind == "gov":
        return _label("gouvernorat", vocab_names.get(c.payload, str(c.payload)))  # type: ignore[arg-type]
    if c.kind == "zone":
        return _label("zone", c.payload.zone)  # type: ignore[attr-defined]
    if c.kind == "proc":
        return _label("procedure", str(c.payload))
    return _label(c.kind, str(c.payload))


def _governorate_names(codes: set[int]) -> dict[int, str]:
    if not codes:
        return {}
    from modules.insights import geo
    names: dict[int, str] = {}
    for code in codes:
        try:
            names[code] = geo.by_code(code).fr
        except KeyError:
            names[code] = str(code)
    return names


def negations_in(toks: list[Token]) -> tuple[str, ...]:
    found: list[str] = []
    for i, tok in enumerate(toks):
        vs = _variants(tok)
        if any(v in ask_vocab.NEGATIONS for v in vs) or (
                i > 0 and any(v == ask_vocab.NEGATION_NOT_FIRST for v in (tok.folded, *vs))):
            found.append(tok.written)
    return tuple(found)


def parse(question: str, vocab: Vocabulary, as_of: date) -> Parsed:
    reader = _Reader(question, vocab, as_of)
    toks = reader.toks
    negations = negations_in(toks)
    if negations:
        return Parsed(frozenset(), frozenset(), (), frozenset(), frozenset(), frozenset(), (), False, (), negations)
    metrics: set[MetricId] = set()
    govs: set[int] = set()
    zones: list[tuple[ZoneRef, ...]] = []
    procs: set[str] = set()
    steps: set[StageStep] = set()
    periods: set[tuple[str, str]] = set()
    ambiguous: list[str] = []
    nouns: list[list[int]] = []
    leftover: list[int] = []
    ambiguous_cands: list[_Cand] = []
    pending: str | None = None
    i = 0
    while i < len(toks):
        cands = reader.candidates(i)
        if not cands:
            if not reader.is_function_word(i):
                leftover.append(i)
                pending = None
            i += 1
            continue
        chosen, tie = _choose(cands, i, pending)
        end = max(c.end for c in chosen)
        if tie:
            ambiguous_cands += chosen
            pending = None
            i = end
            continue
        head = chosen[0]
        pending = head.payload if head.kind == "kw" and head.payload in ("zone", "gov") else None
        if head.kind == "metric":
            metrics.add(head.payload)  # type: ignore[arg-type]
        elif head.kind == "noun":
            nouns.append(head.matched)
        elif head.kind == "gov":
            govs.add(head.payload)  # type: ignore[arg-type]
        elif head.kind == "zone":
            refs: list[ZoneRef] = []
            for c in chosen:
                if c.payload not in refs:
                    refs.append(c.payload)  # type: ignore[arg-type]
            zones.append(tuple(refs))
        elif head.kind == "proc":
            procs.add(head.payload)  # type: ignore[arg-type]
        elif head.kind == "step":
            steps.add(head.payload)  # type: ignore[arg-type]
        elif head.kind == "period":
            periods.add(head.payload)  # type: ignore[arg-type]
        i = end
    if nouns and not metrics and steps:
        metrics.add("open_tenders")
    else:
        leftover += [j for span in nouns for j in span]
    names = _governorate_names({c.payload for c in ambiguous_cands if c.kind == "gov"})  # type: ignore[misc]
    for c in ambiguous_cands:
        label = _candidate_label(c, names)
        if label not in ambiguous:
            ambiguous.append(label)
    leftover.sort()
    return Parsed(
        frozenset(metrics), frozenset(govs), tuple(zones), frozenset(procs), frozenset(steps), frozenset(periods),
        tuple(toks[j].written for j in leftover), _after_place_word(reader, leftover), tuple(ambiguous), (),
    )


def _after_place_word(reader: _Reader, leftover: list[int]) -> bool:
    """True when there are leftovers and each follows a place word, a place prefix, or another such leftover."""
    if not leftover:
        return False
    marked: set[int] = set()
    for j in leftover:
        tok = reader.toks[j]
        prev = reader.toks[j - 1] if j > 0 else None
        attached = any(tok.folded.startswith(p) and len(tok.folded) - len(p) >= 2 for p in ask_vocab.PLACE_PREFIXES)
        if attached or (prev is not None and (prev.folded in ask_vocab.PLACE_WORDS or (j - 1) in marked)):
            marked.add(j)
    return all(j in marked for j in leftover)
