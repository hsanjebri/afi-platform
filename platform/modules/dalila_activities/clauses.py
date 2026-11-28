"""French clause patterns: propose rows that quote an exact slice of a page. Code only, no model call.

Every pattern here runs in linear time on the input (no nested or overlapping quantifiers). Quotes and conditions are
slices of the original page text; the folded text of `vocabulary.normalise_with_map` is used to find cues and
activities only, and the offset map brings the positions back."""
import re
from functools import lru_cache

from pydantic import BaseModel, ConfigDict

from modules.dalila_activities.contract import Cues, ProposedRow, Vocabulary
from modules.dalila_activities.vocabulary import find_activities, normalise, normalise_with_map

MIN_CLAUSE_CHARS = 10
MAX_CLAUSE_CHARS = 1000

_BLANK_LINE = re.compile(r"\n[^\S\n]*\n")
_LIST_ITEM = re.compile(
    r"^[^\S\n]*(?:[-•*–]|(?:[0-9]{1,3}|[A-Za-z]|[IVX]{1,4})[.)])[^\S\n]", re.MULTILINE)
_SEMICOLON = re.compile(r";")
_SENTENCE_END = re.compile(r"\.(?:[^\S\n]+|[^\S\n]*\n[^\S\n]*)(?=[A-ZÀ-ÖØ-Þ0-9])")


class PageProposal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    rows: list[ProposedRow]
    skipped: dict[str, int]


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _pieces(text: str, start: int, end: int):
    """Trim a clause and cut it at the last whitespace before MAX_CLAUSE_CHARS while it is longer."""
    start, end = _trim(text, start, end)
    while end - start > MAX_CLAUSE_CHARS:
        cut = start + MAX_CLAUSE_CHARS
        while cut > start and not text[cut - 1].isspace() and not text[cut].isspace():
            cut -= 1
        if cut == start:
            cut = start + MAX_CLAUSE_CHARS
        piece_start, piece_end = _trim(text, start, cut)
        if piece_end > piece_start:
            yield piece_start, piece_end
        start, end = _trim(text, cut, end)
    if end > start:
        yield start, end


def segment(text: str) -> list[tuple[int, int]]:
    """Cut a page into clauses; returns (start, end) offsets into `text`. Clauses of fewer than 10 non-space
    characters are dropped; clauses over 1000 characters are cut at the last whitespace before 1000."""
    cuts: list[tuple[int, int]] = []
    for m in _BLANK_LINE.finditer(text):
        cuts.append((m.start(), m.end()))
    for m in _LIST_ITEM.finditer(text):
        cuts.append((m.start(), m.end()))
    for m in _SEMICOLON.finditer(text):
        cuts.append((m.start(), m.end()))
    for m in _SENTENCE_END.finditer(text):
        cuts.append((m.start() + 1, m.end()))
    cuts.sort()
    spans: list[tuple[int, int]] = []
    pos = 0
    for cut_start, cut_end in cuts:
        if cut_start >= pos:
            spans.append((pos, cut_start))
        pos = max(pos, cut_end)
    spans.append((pos, len(text)))
    clauses = []
    for start, end in spans:
        for piece_start, piece_end in _pieces(text, start, end):
            if sum(1 for ch in text[piece_start:piece_end] if not ch.isspace()) >= MIN_CLAUSE_CHARS:
                clauses.append((piece_start, piece_end))
    return clauses


@lru_cache(maxsize=64)
def _cue_patterns(cues: tuple[str, ...]) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(r"(?<!\w)" + re.escape(key)) for key in
                 {normalise(c).strip() for c in cues} if key)


def _matches(normalised: str, cues: list[str]) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for p in _cue_patterns(tuple(cues)) for m in p.finditer(normalised)]


def _first_conditional(normalised: str, cues: Cues) -> int | None:
    found = _matches(normalised, cues.conditional)
    return min(s for s, _ in found) if found else None


def _status_matches(normalised: str, cues: Cues) -> tuple[bool, bool, bool]:
    forbidden = _matches(normalised, cues.forbidden)
    allowed = [(s, e) for s, e in _matches(normalised, cues.allowed)
               if not any(fs <= s and e <= fe for fs, fe in forbidden)]
    conditional = _matches(normalised, cues.conditional)
    return bool(forbidden), bool(allowed), bool(conditional)


def classify(normalised_clause: str, cues: Cues) -> str:
    """`forbidden`, `allowed` or `conditional`; `ambiguous` when allowed and forbidden cues both stay;
    `no_status_cue` when no cue is found. Allowed matches inside a forbidden match are discarded first."""
    forbidden, allowed, conditional = _status_matches(normalised_clause, cues)
    if conditional:
        return "conditional"
    if forbidden and allowed:
        return "ambiguous"
    if forbidden:
        return "forbidden"
    if allowed:
        return "allowed"
    return "no_status_cue"


def propose(vocab: Vocabulary, page_text: str, page_number: int) -> PageProposal:
    """Propose rows for one page. Each row quotes `page_text[start:end].strip()`, a slice of the page."""
    rows: list[ProposedRow] = []
    skipped: dict[str, int] = {}
    seen: set[tuple] = set()

    def skip(reason: str) -> None:
        skipped[reason] = skipped.get(reason, 0) + 1

    for start, end in segment(page_text):
        quote = page_text[start:end]
        normalised, index = normalise_with_map(quote)
        activities: list[str] = []
        for activity_id, _, _ in find_activities(vocab, normalised):
            if activity_id not in activities:
                activities.append(activity_id)
        if not activities:
            continue
        status = classify(normalised, vocab.cues)
        if status in ("ambiguous", "no_status_cue"):
            skip(status)
            continue
        adjacency = bool(_matches(normalised, vocab.cues.adjacency))
        if adjacency and status == "allowed":
            skip("allowed_adjacency")
            continue
        condition = None
        if status == "conditional":
            first = _first_conditional(normalised, vocab.cues)
            condition = quote[index[first]:].strip()
        if adjacency:
            first_id = activities[0]
            targets = activities[1:] or [None]
            candidates = [("adjacency", first_id, other) for other in targets]
        else:
            candidates = [("activity", activity_id, None) for activity_id in activities]
        for kind, activity_id, other in candidates:
            key = (kind, activity_id, other, status, condition)
            if key in seen:
                continue
            seen.add(key)
            rows.append(ProposedRow(kind=kind, activity_id=activity_id, other_activity_id=other, status=status,
                                    condition=condition, quote=quote, page=page_number))
    return PageProposal(rows=rows, skipped=skipped)
