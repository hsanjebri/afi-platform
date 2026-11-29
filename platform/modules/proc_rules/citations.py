"""Citation state of a rule: a legal rule reads active only when a person's confirmation resolves, in the legal
corpus, to that article in a version that is not fictitious (fail closed on any doubt or error)."""
import logging
import threading
import time
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel

from kernel.config import get_settings
from kernel.results import RuleKind, RuleStatus
from modules.proc_legal import contract as legal
from modules.proc_rules import confirmations, decisions
from modules.proc_rules.adapters.yaml_catalogue import (
    Catalogue,
    citation,
    fingerprint,
    get_catalogue,
    kind_is_valid,
    normalize_status,
    pending_fields,
)
from modules.proc_rules.confirmations import RuleConfirmation
from modules.proc_rules.decisions import RuleDecision
from modules.proc_rules.fingerprint_internal import read_snapshot

log = logging.getLogger(__name__)

Missing = Literal["citation_article_missing", "pending_fields", "not_confirmed", "confirmation_outdated",
                  "not_in_corpus", "fictitious_version", "not_a_legal_text", "citation_unverifiable",
                  "citation_text_unbound", "kind_invalid"]
Resolution = Literal["ok", "not_in_corpus", "fictitious_version", "not_a_legal_text"]

ACCEPTED_RANKS = frozenset({"law", "decree", "order"})
SNAPSHOT_SECONDS = 30.0
_KINDS = ("legal", "contractual", "internal", "recommendation")

_lock = threading.Lock()
_snapshot: dict[str, Any] = {"at": 0.0, "rows": None}
_resolved: dict[tuple[str, str, str], Any] = {}


class CitationState(BaseModel):
    rule_id: str
    kind: RuleKind
    catalogue_status: RuleStatus
    status: RuleStatus
    text: str | None = None
    article: str | None = None
    reading: str | None = None
    pending_fields: list[str] = []
    fingerprint: str
    confirmation: RuleConfirmation | None = None
    version: str | None = None
    effective_date: date | None = None
    missing: list[Missing] = []
    review_needed: bool = False          # internal rule: a decision exists but the reviewed snapshot changed
    decision: RuleDecision | None = None  # internal rule: the decision the state reads from
    note: str | None = None              # internal rule: the internal note it cites (id), never a decree article
    flags: list[str] = []


def _caching() -> bool:
    return get_settings().rules_store == "db"


def clear_cache() -> None:
    with _lock:
        _snapshot.update(at=0.0, rows=None)
        _resolved.clear()


def _rows(rule_id: str) -> list[RuleConfirmation]:
    """Confirmations of one rule, by id ascending; one cached snapshot of the table for 30 s with the db store."""
    if not _caching():
        return confirmations.store().list(rule_id)
    with _lock:
        fresh = _snapshot["rows"] is not None and time.monotonic() - _snapshot["at"] < SNAPSHOT_SECONDS
        rows = _snapshot["rows"] if fresh else None
    if rows is None:
        rows = confirmations.store().list()
        with _lock:
            _snapshot.update(at=time.monotonic(), rows=rows)
    return sorted((r for r in rows if r.rule_id == rule_id), key=lambda r: r.id or 0)


def resolve(text_id: str, article: str, version: str) -> tuple[Resolution, "legal.ArticleLookup | None"]:
    """Look the cited article up in the corpus, in the exact version read. Exceptions propagate to the caller."""
    cache_key = (text_id, article, version)
    if _caching():
        with _lock:
            hit = _resolved.get(cache_key)
        if hit is not None:
            return "ok", hit
    found = legal.get_article(text_id, article, version=version)
    if found is None or found.article != article or found.version != version:
        return "not_in_corpus", None
    if found.fictitious:
        return "fictitious_version", found
    if found.label != "legal" or found.rank not in ACCEPTED_RANKS:
        return "not_a_legal_text", found
    if _caching():
        with _lock:
            _resolved[cache_key] = found  # corpus versions are immutable; negative answers are never cached
    return "ok", found


def _reading(entry: dict[str, Any]) -> str | None:
    value = entry.get("reading")
    return value if isinstance(value, str) and value in ("period", "ceiling") else None


def _internal_state(rule_id: str, entry: dict[str, Any], catalogue_status: RuleStatus, at: datetime | None
                    ) -> CitationState:
    """State of an internal rule: only the decision log decides (never the catalogue's status, never a relabel).

    Active iff the last effective decision is a validate whose pinned kind and fingerprint still match the current
    snapshot; any change, any unreadable input, reads inactive with review_needed (fail closed)."""
    kind_raw = entry.get("kind")
    kind = kind_raw if kind_raw in _KINDS else "internal"
    note_id = entry.get("internal_note") if isinstance(entry.get("internal_note"), str) else None
    flags: list[str] = []
    if catalogue_status == "active":
        flags.append("yaml_status_ignored")
    state = CitationState(rule_id=rule_id, kind=kind, catalogue_status=catalogue_status, status="inactive",
                          fingerprint="0" * 64, note=note_id)
    try:
        snap = read_snapshot(rule_id, entry)
        state.fingerprint = snap.fingerprint
        rows = decisions.store().list(rule_id)
        outcome, decision, fold_flags = decisions.fold(rows, "internal" if kind_raw == "internal" else str(kind_raw),
                                                       snap.fingerprint, at)
        state.decision = decision
        flags += fold_flags
        if kind_raw != "internal":  # relabelled: fails closed and is flagged until a person decides
            outcome = "review_needed"
            flags += ["review_needed", "kind_changed"] if "kind_changed" not in flags else []
        state.review_needed = outcome == "review_needed"
        state.status = "active" if outcome == "active" else "inactive"
        state.version = None
    except Exception as exc:  # noqa: BLE001 - fail closed on any store, note or corpus error
        log.warning("internal rule %s unreadable: %s", rule_id, type(exc).__name__)
        state.status, state.review_needed, state.decision = "inactive", True, None
        flags += ["review_needed", "snapshot_unreadable"]
    state.flags = list(dict.fromkeys(flags))
    return state


def citation_state(rule_id: str, cat: Catalogue | None = None, at: datetime | None = None) -> CitationState:
    """Effective status of one rule. KeyError for an unknown rule id; every other failure reads to_confirm.

    `at` reads an internal rule's decision log as it stood at that instant (a past read never changes)."""
    cat = cat or get_catalogue()
    entry = cat.rule(rule_id)
    fp = fingerprint(entry)
    raw_status = entry.get("status")
    catalogue_status = normalize_status(raw_status if isinstance(raw_status, str) else None)
    kind = entry.get("kind") if entry.get("kind") in _KINDS else "contractual"
    if decisions.is_gated(rule_id, entry):
        return _internal_state(rule_id, entry, catalogue_status, at)
    is_legal = rule_id in cat.legal_rules()
    if is_legal:
        kind = "legal"
    if not is_legal:
        return CitationState(rule_id=rule_id, kind=kind, catalogue_status=catalogue_status,
                             status=catalogue_status, fingerprint=fp)

    text, raw_article = citation(entry)
    article = legal.normalize_article_key(raw_article) if raw_article else None
    pending = pending_fields(entry)
    state = CitationState(rule_id=rule_id, kind="legal", catalogue_status=catalogue_status, status="to_confirm",
                          text=text, article=article, reading=_reading(entry), pending_fields=pending,
                          fingerprint=fp)
    if catalogue_status == "inactive":
        state.status = "inactive"
        return state

    if not kind_is_valid(entry):  # a misspelt kind never reads active (fail closed)
        state.missing = ["kind_invalid"]
        return state

    missing: list[Missing] = []
    try:
        if article is None:
            missing.append("citation_article_missing")
        if pending:
            missing.append("pending_fields")
        bound = cat.corpus_text_id(text)  # the corpus text the citation names; a confirmation must be on it
        if bound is None:
            missing.append("citation_text_unbound")
        rows = _rows(rule_id)
        matching = [r for r in rows if r.fingerprint == fp and article is not None
                    and legal.normalize_article_key(r.article) == article]
        counted = [r for r in matching if r.text_id == bound] if bound is not None else []
        if rows:
            state.confirmation = (counted or matching or rows)[-1]
        if bound is not None and not counted:
            missing.append("confirmation_outdated" if rows else "not_confirmed")
        elif counted and not missing:
            chosen = counted[-1]
            outcome, found = resolve(chosen.text_id, article, chosen.version)
            if outcome != "ok":
                missing.append(outcome)
            else:
                state.status = "active"
                state.version = found.version
                state.effective_date = found.effective_date
    except Exception as exc:  # noqa: BLE001 - fail closed on any store or corpus error
        log.warning("citation unverifiable for %s: %s", rule_id, type(exc).__name__)
        state.status, state.version, state.effective_date = "to_confirm", None, None
        missing = ["citation_unverifiable"]
    state.missing = missing
    return state


def effective_status(rule_id: str, cat: Catalogue | None = None) -> RuleStatus:
    return citation_state(rule_id, cat).status
