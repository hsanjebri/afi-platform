"""dalila_activities review: the trust gate. A person adds, edits, rejects rows and confirms a zone's table.

Every function takes the store explicitly. Quotes are checked only with `quotes.quote_on_page` (whitespace aside, no
folding). A confirmation is one attempt of one reviewer: the audit entry is built from the attempt record, and nothing
becomes active before that entry is stored. Audit details never hold a quote, a condition or a name.
"""
import hashlib
import json
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime

from modules.audit import contract as audit
from modules.dalila_activities import checks
from modules.dalila_activities.contract import (
    ACTION_CONFIRMATION_ABANDONED, ACTION_ROW_ADDED, ACTION_ROW_EDITED, ACTION_ROW_REJECTED, ACTION_ZONE_CONFIRMED,
    ActivityRow, Actor, Confirmation, DocumentRead, NewRow, PageSource, ReviewRefused, RowChanges, RowNotFound,
    Vocabulary, ZoneDirectory, ZoneNotFound, ZoneTable,
)
from modules.dalila_activities.quotes import quote_on_page
from modules.dalila_activities.store import KEPT_STATES, ActivityStore, CurrentFingerprint
from modules.dalila_activities.vocabulary import normalise

MODULE = "dalila_activities"
# Not a SHA-256: a fingerprint computed while the vocabulary could not be read matches no expected fingerprint.
FINGERPRINT_UNAVAILABLE = "vocabulary_unavailable"
_FINGERPRINT_ROW_FIELDS = ("id", "version", "kind", "activity_id", "other_activity_id", "status", "condition",
                           "document_id", "page", "quote")


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- fingerprint

def table_fingerprint(rows: list[ActivityRow], documents: list[DocumentRead], vocabulary_fingerprint: str) -> str:
    """SHA-256 of the canonical JSON of the kept rows, the current document ids and the vocabulary fingerprint."""
    kept = [{field: getattr(row, field) for field in _FINGERPRINT_ROW_FIELDS}
            for row in sorted(rows, key=lambda r: r.id) if row.state in KEPT_STATES]
    payload = {
        "rows": kept,
        "documents": sorted(d.id for d in documents if d.current),
        "vocabulary": vocabulary_fingerprint,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def current_fingerprint_for(vocab: Vocabulary,
                            current_vocabulary: Callable[[], Vocabulary] | None = None) -> CurrentFingerprint:
    """The zone fingerprint, recomputed with the vocabulary as it is when the store asks.

    With a provider, every call re-reads the configured vocabulary, so a change between the table read and `begin` or
    between the audit and the activation yields a different fingerprint. A read failure yields `FINGERPRINT_UNAVAILABLE`,
    which matches no expected fingerprint: the store's existing refusal path decides, never the old vocabulary."""
    def fingerprint(rows: list[ActivityRow], documents: list[DocumentRead]) -> str:
        if current_vocabulary is None:
            return table_fingerprint(rows, documents, vocab.fingerprint)
        try:
            current = current_vocabulary()
        except (ValueError, OSError):
            return FINGERPRINT_UNAVAILABLE
        return table_fingerprint(rows, documents, current.fingerprint)
    return fingerprint


# ---------------------------------------------------------------- audit

def _document_sources(store: ActivityStore, document_ids: set[int]) -> list[audit.SourceRef]:
    refs: set[int] = set()
    for document_id in document_ids:
        document = store.get_document(document_id)
        if document is not None:
            refs.add(document.zone_document_id)
    return [audit.SourceRef(kind="document", ref=f"zone_document:{ref}") for ref in sorted(refs)]


def _audit_row(store: ActivityStore, action: str, verb: str, row: ActivityRow, actor: Actor) -> None:
    """One entry per row change, no validation; an `AuditWriteFailed` propagates (the change is already stored)."""
    audit.record(audit.AuditEvent(
        dedupe_key=f"dalila_activities:zone:{row.zone_code}:row:{row.id}:v{row.version}:{verb}",
        at=_now(), actor=actor.id, actor_kind="user", module=MODULE, action=action,
        target=f"activity_row:{row.id}", sources=_document_sources(store, {row.document_id}),
        details={"zone_code": row.zone_code, "row_id": row.id, "version": row.version, "kind": row.kind,
                 "status": row.status},
    ))


# ---------------------------------------------------------------- reads

def _specification_types(vocab: Vocabulary) -> set[str]:
    return {normalise(t).strip() for t in vocab.specification_doc_types}


def _unread_documents(store: ActivityStore, directory: ZoneDirectory, vocab: Vocabulary, zone_code: int) -> int:
    types = _specification_types(vocab)
    return sum(1 for ref in directory.zone_documents(zone_code)
               if normalise(ref.doc_type).strip() in types and store.current_document(ref.id) is None)


def _page_counts(store: ActivityStore, documents: list[DocumentRead]) -> dict[int, dict[PageSource, int]]:
    counts: dict[int, dict[PageSource, int]] = {}
    for document in documents:
        per_source: dict[PageSource, int] = {}
        for page in store.pages(document.id):
            per_source[page.source] = per_source.get(page.source, 0) + 1
        counts[document.id] = per_source
    return counts


def _confirmation_current(store: ActivityStore, vocab: Vocabulary, confirmation: Confirmation | None) -> bool:
    """One definition of staleness, shared with the checks: the table never says current when they would not answer."""
    return confirmation is not None and checks.staleness(store, vocab, confirmation) is None


def get_zone_table(store: ActivityStore, directory: ZoneDirectory, vocab: Vocabulary, zone_code: int) -> ZoneTable:
    if not directory.zone_exists(zone_code):
        raise ZoneNotFound(str(zone_code))
    documents = store.list_documents(zone_code)
    rows = store.list_rows(zone_code)
    current = [d for d in documents if d.current]
    counts = _page_counts(store, current)
    confirmation = store.active_confirmation(zone_code)
    pending_fingerprint = table_fingerprint(rows, documents, vocab.fingerprint)
    return ZoneTable(
        zone_code=zone_code, documents=documents, page_counts=counts, rows=rows,
        pending_fingerprint=pending_fingerprint,
        confirmation=confirmation,
        confirmation_current=_confirmation_current(store, vocab, confirmation),
        edited_since_confirmation=confirmation is not None and pending_fingerprint != confirmation.fingerprint,
        unread_pages=sum(per.get("unread", 0) for per in counts.values()),
        unread_documents=_unread_documents(store, directory, vocab, zone_code),
        vocabulary_status=vocab.status, vocabulary_fingerprint=vocab.fingerprint,
    )


# ---------------------------------------------------------------- row writes

def _check_vocabulary_ids(vocab: Vocabulary, *activity_ids: str | None) -> None:
    known = {entry.id for entry in vocab.entries}
    if any(activity_id is not None and activity_id not in known for activity_id in activity_ids):
        raise ReviewRefused("unknown_activity")


def _check_citation(store: ActivityStore, zone_code: int, document_id: int, page: int, quote: str) -> None:
    """The cited document is a current version of this zone, the page is read, the quote is on it."""
    document = store.get_document(document_id)
    if document is None or document.zone_code != zone_code:
        raise ReviewRefused("document_not_in_zone")
    if not document.current:
        raise ReviewRefused("document_not_current")
    if not 1 <= page <= document.page_count:
        raise ReviewRefused("page_out_of_range")
    stored = store.get_page(document_id, page)
    if stored is None:
        raise ReviewRefused("page_out_of_range")
    if stored.source == "unread":
        raise ReviewRefused("page_unread")
    if not quote_on_page(quote, stored.text):
        raise ReviewRefused("quote_not_on_page")


def add_row(store: ActivityStore, vocab: Vocabulary, new: NewRow, actor: Actor) -> ActivityRow:
    _check_vocabulary_ids(vocab, new.activity_id, new.other_activity_id)
    _check_citation(store, new.zone_code, new.document_id, new.page, new.quote)
    row = store.insert_row(new, "person")
    _audit_row(store, ACTION_ROW_ADDED, "added", row, actor)
    return row


def _open_row(store: ActivityStore, row_id: int, expected_version: int) -> ActivityRow:
    row = store.get_row(row_id)
    if row is None:
        raise RowNotFound(str(row_id))
    if row.state == "rejected":
        raise ReviewRefused("row_decided")
    if row.version != expected_version:
        raise ReviewRefused("row_changed")
    return row


def edit_row(store: ActivityStore, vocab: Vocabulary, row_id: int, expected_version: int, changes: RowChanges,
             actor: Actor) -> ActivityRow:
    """Applies the set fields, re-validates the merged row, re-checks the citation when page or quote change.

    `condition` and `other_activity_id` apply when explicitly set (None clears them); for every other field None means
    unchanged. A confirmed row returns to pending."""
    row = _open_row(store, row_id, expected_version)
    updates = {name: getattr(changes, name) for name in changes.model_fields_set
               if getattr(changes, name) is not None or name in ("condition", "other_activity_id")}
    merged = ActivityRow(**(row.model_dump() | updates | {"state": "pending"}))  # the shared row rules apply here
    if "activity_id" in updates or "other_activity_id" in updates:
        _check_vocabulary_ids(vocab, updates.get("activity_id"), updates.get("other_activity_id"))
    if "page" in updates or "quote" in updates:
        _check_citation(store, merged.zone_code, merged.document_id, merged.page, merged.quote)
    saved = store.save_row(merged, expected_version)
    if saved is None:
        raise ReviewRefused("row_changed")
    _audit_row(store, ACTION_ROW_EDITED, "edited", saved, actor)
    return saved


def reject_row(store: ActivityStore, row_id: int, expected_version: int, actor: Actor) -> ActivityRow:
    row = _open_row(store, row_id, expected_version)
    saved = store.save_row(row.model_copy(update={"state": "rejected"}), expected_version)
    if saved is None:
        raise ReviewRefused("row_changed")
    _audit_row(store, ACTION_ROW_REJECTED, "rejected", saved, actor)
    return saved


# ---------------------------------------------------------------- confirmation

def _check_confirmable(store: ActivityStore, directory: ZoneDirectory, vocab: Vocabulary, zone_code: int,
                       expected_fingerprint: str, accept_incomplete: bool) -> tuple[int, int]:
    """The refusals, in the plan's order; returns (unread_pages, unread_documents)."""
    documents = store.list_documents(zone_code)
    current = [d for d in documents if d.current]
    if not current:
        raise ReviewRefused("no_document_read")
    rows = store.list_rows(zone_code)
    if table_fingerprint(rows, documents, vocab.fingerprint) != expected_fingerprint:
        raise ReviewRefused("table_changed")
    kept = [row for row in rows if row.state in KEPT_STATES]
    current_ids = {d.id for d in current}
    superseded = sum(1 for row in kept if row.document_id not in current_ids)
    if superseded:
        raise ReviewRefused(f"superseded_rows:{superseded}")
    known = {entry.id for entry in vocab.entries}
    unknown = sorted({a for row in kept for a in (row.activity_id, row.other_activity_id)
                      if a is not None and a not in known})
    if unknown:
        raise ReviewRefused(f"unknown_activity:{','.join(unknown)}")
    statuses: dict[str, set[str]] = defaultdict(set)
    for row in kept:
        if row.kind == "activity":
            statuses[row.activity_id].add(row.status)
    conflicting = sorted(activity for activity, found in statuses.items() if len(found) > 1)
    if conflicting:
        raise ReviewRefused(f"conflicting_rows:{','.join(conflicting)}")
    unread_pages = sum(1 for d in current for page in store.pages(d.id) if page.source == "unread")
    unread_documents = _unread_documents(store, directory, vocab, zone_code)
    if (unread_pages or unread_documents) and not accept_incomplete:
        raise ReviewRefused(f"incomplete:{unread_pages}:{unread_documents}")
    return unread_pages, unread_documents


def _audit_confirmation(store: ActivityStore, attempt: Confirmation) -> None:
    """Built from the attempt record only: the stored confirmer is the audit actor and the validating person."""
    at = _now()
    document_ids = {row.document_id for row in store.snapshot(attempt.id)}
    audit.record(audit.AuditEvent(
        dedupe_key=attempt.audit_key, at=at, actor=attempt.confirmed_by_id, actor_kind="user", module=MODULE,
        action=ACTION_ZONE_CONFIRMED, target=f"zone:{attempt.zone_code}",
        sources=_document_sources(store, document_ids),
        validation=audit.Validation(by=attempt.confirmed_by_id, at=at, decision="confirmed"),
        details={"zone_code": attempt.zone_code, "confirmation_id": attempt.id, "fingerprint": attempt.fingerprint,
                 "vocabulary_fingerprint": attempt.vocabulary_fingerprint,
                 "vocabulary_status": attempt.vocabulary_status, "row_count": attempt.row_count,
                 "accepted_incomplete": attempt.accepted_incomplete, "unread_pages": attempt.unread_pages,
                 "unread_documents": attempt.unread_documents},
    ))


def _audit_abandoned(attempt: Confirmation) -> None:
    audit.record(audit.AuditEvent(
        dedupe_key=f"dalila_activities:zone:{attempt.zone_code}:confirmation:{attempt.id}:{attempt.nonce}:abandoned",
        at=_now(), actor=attempt.confirmed_by_id, actor_kind="user", module=MODULE,
        action=ACTION_CONFIRMATION_ABANDONED, target=f"zone:{attempt.zone_code}",
        details={"zone_code": attempt.zone_code, "confirmation_id": attempt.id},
    ))


def confirm_zone(store: ActivityStore, directory: ZoneDirectory, vocab: Vocabulary, zone_code: int,
                 expected_fingerprint: str, actor: Actor, accept_incomplete: bool = False, *,
                 current_vocabulary: Callable[[], Vocabulary] | None = None) -> Confirmation:
    if not directory.zone_exists(zone_code):
        raise ZoneNotFound(str(zone_code))
    unread_pages, unread_documents = _check_confirmable(
        store, directory, vocab, zone_code, expected_fingerprint, accept_incomplete)
    fingerprint_of = current_fingerprint_for(vocab, current_vocabulary)
    attempt = store.begin_confirmation(
        zone_code, expected_fingerprint, fingerprint_of, vocab.fingerprint, vocab.status, actor, accept_incomplete,
        unread_pages, unread_documents, uuid.uuid4().hex)
    if attempt is None:
        raise ReviewRefused("table_changed")
    try:
        _audit_confirmation(store, attempt)
    except Exception:
        try:
            store.fail_confirmation(attempt.id)
        except Exception:  # best effort: the original error is the one that matters
            pass
        raise
    result, decided = store.activate_confirmation(attempt.id, fingerprint_of)
    if result == "activated":
        return decided
    if result == "abandoned":
        _audit_abandoned(decided)
        raise ReviewRefused("superseded")
    if result == "already_confirmed":
        raise ReviewRefused("already_confirmed")
    raise ReviewRefused("not_pending")
