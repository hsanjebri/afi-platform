"""Pseudonymise and restore: placeholders for bidders, persons, amounts and references.

A placeholder key is `name_key` (letters and digits only) for names and `exact_key` for amounts and
references, so two written forms of a number never share a placeholder. Each call stores the written form
it replaced; `restore` returns exactly that form and only for the placeholders this call issued. No error
raised here carries a text, a known value or an original.
"""
import re

from modules.guards.contract import (
    MAX_KNOWN_VALUE_CHARS, MAX_KNOWN_VALUES, MAX_MATCH_CANDIDATES, MAX_TEXT_CHARS, PLACEHOLDER_PATTERN,
    GuardsError, GuardsRefused, MappingNotFound, Pseudonym, PseudonymisedText, PseudonymiseRequest,
)
from modules.guards.detectors import PSEUDONYM_ORDER, TooComplex, detect, resolve
from modules.guards.store import Store
from modules.guards.text import exact_key, name_key

_PLACEHOLDER = re.compile(PLACEHOLDER_PATTERN)
_NAME_KINDS = frozenset({"bidder", "person"})


def _check_limits(request: PseudonymiseRequest) -> None:
    if len(request.text) > MAX_TEXT_CHARS:
        raise GuardsRefused("input over a limit")
    for values in (request.known_bidders, request.known_persons, request.known_references):
        if len(values) > MAX_KNOWN_VALUES or any(len(v) > MAX_KNOWN_VALUE_CHARS for v in values):
            raise GuardsRefused("input over a limit")


def _neutralise(text: str) -> str:
    """Brackets of any placeholder-shaped text become parentheses, so the model cannot be handed a forgery."""
    return _PLACEHOLDER.sub(lambda m: "(" + m.group(0)[1:-1] + ")", text)


def pseudonymise(request: PseudonymiseRequest, store: Store) -> PseudonymisedText:
    _check_limits(request)
    text = _neutralise(request.text)
    failure: str | None = None
    result: PseudonymisedText | None = None
    try:
        result = _pseudonymise(request, text, store)
    except GuardsError:
        raise
    except TooComplex:
        failure = "input too complex"
    except Exception:
        failure = "internal failure"
    if result is None:
        raise GuardsRefused(failure or "internal failure")
    return result


def _pseudonymise(request: PseudonymiseRequest, text: str, store: Store) -> PseudonymisedText:
    known = {"bidder": request.known_bidders, "person": request.known_persons,
             "reference": request.known_references}
    spans = resolve(
        detect(text, known=known, pattern_kinds=frozenset({"amount"}), max_candidates=MAX_MATCH_CANDIDATES),
        PSEUDONYM_ORDER,
    )
    keyed: list[tuple[str, str, int, int]] = []
    firsts: dict[tuple[str, str], str] = {}
    for span in spans:
        written = text[span.start:span.end]
        key = name_key(written) if span.kind in _NAME_KINDS else exact_key(written)
        if not key:
            raise GuardsRefused("empty pseudonym key")
        keyed.append((span.kind, key, span.start, span.end))
        firsts.setdefault((span.kind, key), written)
    items = [(kind, key, written) for (kind, key), written in firsts.items()]
    mapping_id, issue_id, placeholders = store.assign(request.scope, items)
    pieces: list[str] = []
    done = 0
    for kind, key, start, end in keyed:  # spans are sorted and disjoint
        pieces.append(text[done:start])
        pieces.append(placeholders[(kind, key)])
        done = end
    pieces.append(text[done:])
    out = "".join(pieces)
    used: dict[str, str] = {}
    for kind, key, _, _ in keyed:
        used.setdefault(placeholders[(kind, key)], kind)
    pseudonyms = [Pseudonym(placeholder=p, kind=k) for p, k in used.items()]
    return PseudonymisedText(text=out, mapping_id=mapping_id, issue_id=issue_id, pseudonyms=pseudonyms)


def restore(text: str, issued: PseudonymisedText, store: Store) -> str:
    """Put back the written forms this call replaced; any other placeholder stays as literal text."""
    mapping_id, originals = store.lookup_issue(issued.issue_id)
    wanted = {p.placeholder for p in issued.pseudonyms}
    if mapping_id != issued.mapping_id or not wanted <= originals.keys():
        raise MappingNotFound("no mapping for this issue")
    return _PLACEHOLDER.sub(lambda m: originals[m.group(0)] if m.group(0) in wanted else m.group(0), text)
