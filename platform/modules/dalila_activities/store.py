"""dalila_activities store: the persistence protocol and its in-memory implementation.

Every write that touches a zone's documents, pages, rows or confirmations takes that zone's lock first (in SQL a row of
`zone_locks`, here one re-entrant lock per zone). Reads never take a zone lock. Nothing read from a document is put in an
error message.
"""
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Protocol

from modules.dalila_activities.contract import (
    ActivationResult, ActivityRow, Actor, Confirmation, DocumentNotFound, DocumentRead, NewRow, Page, PageSource,
    ProposedBy, ProposedRow, RowNotFound,
)

# (all rows of the zone, all document versions of the zone) -> fingerprint; the caller's function does the filtering
CurrentFingerprint = Callable[[list[ActivityRow], list[DocumentRead]], str]

KEPT_STATES = ("pending", "confirmed")


class ActivityStore(Protocol):
    def get_document(self, document_id: int) -> DocumentRead | None: ...

    def document_by_sha(self, zone_document_id: int, sha256: str) -> DocumentRead | None: ...

    def current_document(self, zone_document_id: int) -> DocumentRead | None: ...

    def list_documents(self, zone_code: int) -> list[DocumentRead]:
        """Every version of every document of the zone, ordered by id, with `current` set."""
        ...

    def pages(self, document_id: int) -> list[Page]: ...

    def get_page(self, document_id: int, number: int) -> Page | None: ...

    def get_row(self, row_id: int) -> ActivityRow | None: ...

    def list_rows(self, zone_code: int) -> list[ActivityRow]:
        """Every row of the zone in every state (rejected included), ordered by id."""
        ...

    def get_confirmation(self, confirmation_id: int) -> Confirmation | None: ...

    def active_confirmation(self, zone_code: int) -> Confirmation | None: ...

    def snapshot(self, confirmation_id: int) -> list[ActivityRow]:
        """The frozen rows of an attempt (state `confirmed`, version as at the snapshot), ordered by row id."""
        ...

    def ping(self) -> bool: ...

    def save_extraction(self, zone_code: int, zone_document_id: int, file_name: str, sha256: str,
                        pages: list[tuple[int, PageSource, str]], rows: list[ProposedRow],
                        at: datetime) -> DocumentRead: ...

    def make_current(self, document_id: int, at: datetime) -> DocumentRead: ...

    def insert_row(self, new: NewRow, proposed_by: ProposedBy) -> ActivityRow: ...

    def save_row(self, row: ActivityRow, expected_version: int) -> ActivityRow | None: ...

    def begin_confirmation(self, zone_code: int, expected_fingerprint: str, current_fingerprint: CurrentFingerprint,
                           vocabulary_fingerprint: str, vocabulary_status: str, actor: Actor,
                           accepted_incomplete: bool, unread_pages: int, unread_documents: int,
                           nonce: str) -> Confirmation | None: ...

    def activate_confirmation(self, confirmation_id: int,
                              current_fingerprint: CurrentFingerprint) -> tuple[ActivationResult, Confirmation]: ...

    def fail_confirmation(self, confirmation_id: int) -> None: ...


def _now() -> datetime:
    return datetime.now(UTC)


class MemoryStore:
    """In-memory `ActivityStore`. Lock order: a zone lock first, then the state mutex; never the reverse."""

    def __init__(self) -> None:
        self._mutex = threading.RLock()
        self._zone_locks: dict[int, threading.RLock] = {}
        self._documents: dict[int, DocumentRead] = {}
        self._pages: dict[int, dict[int, Page]] = {}
        self._rows: dict[int, ActivityRow] = {}
        self._confirmations: dict[int, Confirmation] = {}
        self._snapshots: dict[int, list[ActivityRow]] = {}
        self._next_document = 1
        self._next_row = 1
        self._next_confirmation = 1

    # ------------------------------------------------------------ locks

    @contextmanager
    def _zone_lock(self, zone_code: int) -> Iterator[None]:
        with self._mutex:
            lock = self._zone_locks.setdefault(zone_code, threading.RLock())
        with lock:
            yield

    def _zone_of_document(self, document_id: int) -> int:
        with self._mutex:
            document = self._documents.get(document_id)
        if document is None:
            raise DocumentNotFound(str(document_id))
        return document.zone_code

    # ------------------------------------------------------------ reads

    def get_document(self, document_id: int) -> DocumentRead | None:
        with self._mutex:
            return self._documents.get(document_id)

    def document_by_sha(self, zone_document_id: int, sha256: str) -> DocumentRead | None:
        with self._mutex:
            for document in self._documents.values():
                if document.zone_document_id == zone_document_id and document.sha256 == sha256:
                    return document
        return None

    def current_document(self, zone_document_id: int) -> DocumentRead | None:
        with self._mutex:
            for document in self._documents.values():
                if document.zone_document_id == zone_document_id and document.current:
                    return document
        return None

    def list_documents(self, zone_code: int) -> list[DocumentRead]:
        with self._mutex:
            return sorted((d for d in self._documents.values() if d.zone_code == zone_code), key=lambda d: d.id)

    def pages(self, document_id: int) -> list[Page]:
        with self._mutex:
            return [page for _, page in sorted(self._pages.get(document_id, {}).items())]

    def get_page(self, document_id: int, number: int) -> Page | None:
        with self._mutex:
            return self._pages.get(document_id, {}).get(number)

    def get_row(self, row_id: int) -> ActivityRow | None:
        with self._mutex:
            return self._rows.get(row_id)

    def list_rows(self, zone_code: int) -> list[ActivityRow]:
        with self._mutex:
            return sorted((r for r in self._rows.values() if r.zone_code == zone_code), key=lambda r: r.id)

    def get_confirmation(self, confirmation_id: int) -> Confirmation | None:
        with self._mutex:
            return self._confirmations.get(confirmation_id)

    def active_confirmation(self, zone_code: int) -> Confirmation | None:
        with self._mutex:
            return self._active(zone_code)

    def snapshot(self, confirmation_id: int) -> list[ActivityRow]:
        with self._mutex:
            return list(self._snapshots.get(confirmation_id, []))

    def ping(self) -> bool:
        return True

    def _active(self, zone_code: int) -> Confirmation | None:
        for confirmation in self._confirmations.values():
            if confirmation.zone_code == zone_code and confirmation.state == "active":
                return confirmation
        return None

    # ------------------------------------------------------------ documents

    def save_extraction(self, zone_code: int, zone_document_id: int, file_name: str, sha256: str,
                        pages: list[tuple[int, PageSource, str]], rows: list[ProposedRow],
                        at: datetime) -> DocumentRead:
        """One atomic write: older versions stop being current, the new version, its pages and its rows are stored."""
        with self._zone_lock(zone_code):
            with self._mutex:
                if self.document_by_sha(zone_document_id, sha256) is not None:
                    raise ValueError("this version of the document is already stored")
                numbers = [number for number, _, _ in pages]
                if len(set(numbers)) != len(numbers):
                    raise ValueError("page numbers must be unique")
                for old in [d for d in self._documents.values()
                            if d.zone_document_id == zone_document_id and d.current]:
                    self._documents[old.id] = old.model_copy(update={"current": False})
                document = DocumentRead(
                    id=self._next_document, zone_code=zone_code, zone_document_id=zone_document_id,
                    file_name=file_name, sha256=sha256, page_count=len(pages), read_at=at, last_read_at=at,
                    current=True)
                self._next_document += 1
                self._documents[document.id] = document
                self._pages[document.id] = {
                    number: Page(document_id=document.id, number=number, source=source, text=text)
                    for number, source, text in pages
                }
                for proposed in rows:
                    self._add_row(proposed.model_dump() | {"zone_code": zone_code, "document_id": document.id},
                                  "pattern", at)
                return document

    def make_current(self, document_id: int, at: datetime) -> DocumentRead:
        """This version becomes the only current one of its `zone_document_id`; nothing else is written."""
        zone_code = self._zone_of_document(document_id)
        with self._zone_lock(zone_code):
            with self._mutex:
                target = self._documents[document_id]
                for other in [d for d in self._documents.values()
                              if d.zone_document_id == target.zone_document_id and d.current and d.id != document_id]:
                    self._documents[other.id] = other.model_copy(update={"current": False})
                updated = target.model_copy(update={"current": True, "last_read_at": at})
                self._documents[document_id] = updated
                return updated

    # ------------------------------------------------------------ rows

    def _add_row(self, fields: dict, proposed_by: ProposedBy, at: datetime) -> ActivityRow:
        row = ActivityRow(**fields, id=self._next_row, proposed_by=proposed_by, state="pending", version=1,
                          created_at=at, updated_at=at)
        self._next_row += 1
        self._rows[row.id] = row
        return row

    def insert_row(self, new: NewRow, proposed_by: ProposedBy) -> ActivityRow:
        with self._zone_lock(new.zone_code):
            with self._mutex:
                document = self._documents.get(new.document_id)
                if document is None or document.zone_code != new.zone_code:
                    raise DocumentNotFound(str(new.document_id))
                return self._add_row(new.model_dump(), proposed_by, _now())

    def save_row(self, row: ActivityRow, expected_version: int) -> ActivityRow | None:
        """Stores the row with version + 1; `None` when the stored version is not `expected_version`."""
        with self._mutex:
            stored = self._rows.get(row.id)
        if stored is None:
            raise RowNotFound(str(row.id))
        with self._zone_lock(stored.zone_code):
            with self._mutex:
                stored = self._rows[row.id]
                if stored.version != expected_version:
                    return None
                saved = row.model_copy(update={
                    "zone_code": stored.zone_code, "created_at": stored.created_at,
                    "version": stored.version + 1, "updated_at": _now(),
                })
                self._rows[row.id] = saved
                return saved

    # ------------------------------------------------------------ confirmations

    def begin_confirmation(self, zone_code: int, expected_fingerprint: str, current_fingerprint: CurrentFingerprint,
                           vocabulary_fingerprint: str, vocabulary_status: str, actor: Actor,
                           accepted_incomplete: bool, unread_pages: int, unread_documents: int,
                           nonce: str) -> Confirmation | None:
        """Always inserts a new `pending_audit` attempt for `actor`; `None` when the table is not the one expected."""
        with self._zone_lock(zone_code):
            with self._mutex:
                rows = self.list_rows(zone_code)
                if current_fingerprint(rows, self.list_documents(zone_code)) != expected_fingerprint:
                    return None
                kept = [row.model_copy(update={"state": "confirmed"}) for row in rows if row.state in KEPT_STATES]
                confirmation_id = self._next_confirmation
                self._next_confirmation += 1
                confirmation = Confirmation(
                    id=confirmation_id, zone_code=zone_code, state="pending_audit", fingerprint=expected_fingerprint,
                    vocabulary_fingerprint=vocabulary_fingerprint, vocabulary_status=vocabulary_status,
                    row_count=len(kept), accepted_incomplete=accepted_incomplete, unread_pages=unread_pages,
                    unread_documents=unread_documents, confirmed_by_id=actor.id, confirmed_by_name=actor.name,
                    confirmed_at=_now(), nonce=nonce,
                    audit_key=f"dalila_activities:zone:{zone_code}:confirmation:{confirmation_id}:{nonce}")
                self._confirmations[confirmation_id] = confirmation
                self._snapshots[confirmation_id] = kept
                return confirmation

    def _set_state(self, confirmation: Confirmation, state: str) -> Confirmation:
        updated = confirmation.model_copy(update={"state": state})
        self._confirmations[confirmation.id] = updated
        return updated

    def activate_confirmation(self, confirmation_id: int,
                              current_fingerprint: CurrentFingerprint) -> tuple[ActivationResult, Confirmation]:
        """Compare-and-set: `not_pending`, `abandoned`, `already_confirmed` or `activated`, decided in that order."""
        with self._mutex:
            attempt = self._confirmations.get(confirmation_id)
        if attempt is None:
            raise LookupError(str(confirmation_id))
        zone_code = attempt.zone_code
        with self._zone_lock(zone_code):
            with self._mutex:
                attempt = self._confirmations[confirmation_id]
                if attempt.state != "pending_audit":
                    return "not_pending", attempt
                if current_fingerprint(self.list_rows(zone_code), self.list_documents(zone_code)) != attempt.fingerprint:
                    return "abandoned", self._set_state(attempt, "abandoned")
                active = self._active(zone_code)
                if active is not None and active.fingerprint == attempt.fingerprint:
                    return "already_confirmed", self._set_state(attempt, "already_confirmed")
                if active is not None:
                    self._set_state(active, "superseded")
                for frozen in self._snapshots[confirmation_id]:
                    live = self._rows.get(frozen.id)
                    if live is not None and live.version == frozen.version and live.state == "pending":
                        self._rows[live.id] = live.model_copy(update={"state": "confirmed"})
                return "activated", self._set_state(attempt, "active")

    def fail_confirmation(self, confirmation_id: int) -> None:
        """A `pending_audit` attempt becomes `audit_failed`; an attempt in any other state is left alone."""
        with self._mutex:
            attempt = self._confirmations.get(confirmation_id)
        if attempt is None:
            return
        with self._zone_lock(attempt.zone_code):
            with self._mutex:
                attempt = self._confirmations[confirmation_id]
                if attempt.state == "pending_audit":
                    self._set_state(attempt, "audit_failed")
