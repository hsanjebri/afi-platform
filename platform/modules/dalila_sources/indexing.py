"""dalila_sources index gateway: default store, the indexer that talks to retrieval, personal-data redaction
through the guards contract, the fingerprint of what retrieval holds, and `reconcile_source`.

`reconcile_source` is the only place that calls retrieval for this module. Nothing fetched is logged or put in an
exception message here: errors carry a reason code or a class name only.
"""
import difflib
import hashlib
import json
import re
import threading
from datetime import datetime
from typing import Protocol

from modules.dalila_sources.contract import COLLECTION, RetrievalAction, SourceStatus
from modules.dalila_sources.settings import get_dalila_sources_settings
from modules.dalila_sources.store import MemorySourcesStore, SourcesStore
from modules.guards import contract as guards
from modules.retrieval import contract as retrieval

REDACTION_SCHEME = "guards.redact_personal_data/3"

# Blank-line paragraph separator: a newline, optional spaces, another newline, and any further blank lines.
_SEPARATOR = re.compile(r"(\n[ \t\r]*\n(?:[ \t\r]*\n)*)")

_memory_store: MemorySourcesStore | None = None
_memory_lock = threading.Lock()


def default_store() -> SourcesStore:
    """The store chosen by `DALILA_SOURCES_STORE`: a process-wide memory store, or the SQL store on the module engine."""
    global _memory_store
    if get_dalila_sources_settings().store == "memory":
        with _memory_lock:
            if _memory_store is None:
                _memory_store = MemorySourcesStore()
            return _memory_store
    from modules.dalila_sources.adapters.sql import SqlSourcesStore
    return SqlSourcesStore()


def _reset_memory_store() -> None:
    global _memory_store
    with _memory_lock:
        _memory_store = None


# ---- retrieval -------------------------------------------------------------------------------------------------

class Indexer(Protocol):
    def index(self, document: retrieval.Document) -> None: ...
    def withdraw(self, source_id: str) -> None: ...


class RetrievalIndexer:
    """The production indexer: retrieval through its contract."""

    def index(self, document: retrieval.Document) -> None:
        retrieval.index([document])

    def withdraw(self, source_id: str) -> None:
        retrieval.delete_documents(COLLECTION, [source_id])


# ---- redaction -------------------------------------------------------------------------------------------------

class RedactionUnsafe(Exception):
    """Redaction cannot be shown to be complete: a paragraph too long to cut, or a finding across a cut."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RedactionFailed(Exception):
    """Guards raised. Carries the exception class name only."""

    def __init__(self, error_type: str) -> None:
        super().__init__(error_type)
        self.error_type = error_type


class Redactor(Protocol):
    def redact(self, text: str) -> str:
        """Return the text with personal data replaced. Raises RedactionUnsafe or RedactionFailed."""
        ...


def _removal_touches(raw: str, redacted: str, cut_start: int, cut_end: int) -> bool:
    """True when a span of `raw` that redaction replaced touches or crosses [cut_start, cut_end)."""
    matcher = difflib.SequenceMatcher(None, raw, redacted, autojunk=False)
    for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
        if tag != "equal" and i1 <= cut_end and i2 >= cut_start:
            return True
    return False


class GuardsRedactor:
    """Redaction through `guards.redact_personal_data`, cut only at blank-line paragraph boundaries."""

    PIECE_MAX = 200_000  # guards' own limit on one call
    # Bounds guards keeps: an e-mail is at most 320 characters (64 + 1 + 255), a list phone at most 128, and the
    # whitespace between two digit groups of one phone at most 16 original characters. A single digit run is not
    # bounded in total length. A phone split by a paragraph cut is therefore short and lies within the boundary
    # window on each side of the cut (where the raw window is redacted and compared), or its parts are each still
    # detected on their own. 1,024 gives more than three times the e-mail margin and contains the context guards
    # examines around a trigger, so the window is 2,048 characters across a cut.
    BOUNDARY_WINDOW = 1_024

    def redact(self, text: str) -> str:
        parts = _SEPARATOR.split(text)  # paragraph, separator, paragraph, ...
        paragraphs = parts[0::2]
        separators = parts[1::2]
        if any(len(p) > self.PIECE_MAX for p in paragraphs):
            raise RedactionUnsafe("no_paragraph_boundary")
        # Pack whole paragraphs greedily; `cuts` holds the separator that sits between two pieces.
        pieces: list[str] = []
        cuts: list[str] = []
        current = paragraphs[0]
        for sep, para in zip(separators, paragraphs[1:], strict=True):
            if len(current) + len(sep) + len(para) <= self.PIECE_MAX:
                current += sep + para
            else:
                pieces.append(current)
                cuts.append(sep)
                current = para
        pieces.append(current)
        try:
            redacted = [guards.redact_personal_data(p).text for p in pieces]
        except Exception as exc:
            raise RedactionFailed(type(exc).__name__) from None
        # The raw text on both sides of each cut, before any per-piece redaction: a value split by a cut is only seen
        # whole here. Any removal in the raw window that touches or crosses the cut makes the document unsafe.
        raw_cuts: list[tuple[int, int]] = []  # (start, end) of each cut separator in the original text
        offset = 0
        for i, piece in enumerate(pieces[:-1]):
            offset += len(piece)
            raw_cuts.append((offset, offset + len(cuts[i])))
            offset += len(cuts[i])
        for start, end in raw_cuts:
            lo = max(0, start - self.BOUNDARY_WINDOW)
            window = text[lo: end + self.BOUNDARY_WINDOW]
            try:
                result = guards.redact_personal_data(window)
            except Exception as exc:
                raise RedactionFailed(type(exc).__name__) from None
            if result.removed and _removal_touches(window, result.text, start - lo, end - lo):
                raise RedactionUnsafe("boundary_finding")
        out: list[str] = []
        spans: list[tuple[int, int]] = []  # (start, end) of each cut separator in the joined text
        offset = 0
        for i, piece in enumerate(redacted):
            out.append(piece)
            offset += len(piece)
            if i < len(cuts):
                out.append(cuts[i])
                spans.append((offset, offset + len(cuts[i])))
                offset += len(cuts[i])
        joined = "".join(out)
        for start, end in spans:
            window = joined[max(0, start - self.BOUNDARY_WINDOW): end + self.BOUNDARY_WINDOW]
            try:
                removed = guards.redact_personal_data(window).removed
            except Exception as exc:
                raise RedactionFailed(type(exc).__name__) from None
            if removed:
                raise RedactionUnsafe("boundary_finding")
        return joined


# ---- fingerprint -----------------------------------------------------------------------------------------------

def fingerprint(source: SourceStatus, document) -> str:
    """SHA-256 (hex) of the compact JSON list [content_sha256, url, title, level, REDACTION_SCHEME] (ASCII-escaped)."""
    payload = json.dumps([document.content_sha256, source.url, source.title, source.level, REDACTION_SCHEME],
                         separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---- reconcile -------------------------------------------------------------------------------------------------

def _withdraw(store: SourcesStore, indexer: Indexer, source_id: str) -> bool:
    """Delete the source's text from retrieval; `absent` is written only after the delete returned."""
    try:
        indexer.withdraw(source_id)
    except Exception:
        return False
    store.mark_absent(source_id)
    return True


def _not_indexed(store: SourcesStore, indexer: Indexer, source_id: str,
                 reason: RetrievalAction) -> RetrievalAction:
    """The new version is not indexed in this pass: retrieval must not keep text under another fingerprint, so any
    text that may be there (state `present`) is withdrawn now. Returns `reason` (why the new version is not indexed;
    the source ends `absent`), or `withdrawal_failed` when the delete failed (the source stays `withdrawal_pending`
    and the next run retries it)."""
    state = store.get_index_state(source_id)
    if state is not None and state.retrieval_state == "present":
        store.mark_withdrawal_pending(source_id)
        if not _withdraw(store, indexer, source_id):
            return "withdrawal_failed"
    return reason


def reconcile_source(store: SourcesStore, indexer: Indexer, redactor: Redactor, source_id: str,
                     at: datetime) -> RetrievalAction:
    """Make retrieval hold exactly what the store says it should for one source. Never raises for a retrieval or
    guards failure; raises RuntimeError without the run lock, and lets a store failure through.

    Returns `withdrawn`, `withdrawal_failed`, `indexed`, `index_failed`, `redaction_unsafe`, `redaction_failed` or `none`.
    When the new version is not indexed and text may be in retrieval, that text is withdrawn in the same pass and the
    action is the reason the new version was not indexed (`withdrawal_failed` if the delete failed).
    """
    if not store.lock_held():
        raise RuntimeError("run lock not held")
    source = store.get_source(source_id)
    state = store.get_index_state(source_id)
    if source is None or state is None:
        return "none"

    action: RetrievalAction = "none"
    # A pending withdrawal comes first, before and independently of redaction and indexing.
    if state.retrieval_state == "withdrawal_pending":
        if not _withdraw(store, indexer, source_id):
            return "withdrawal_failed"
        action = "withdrawn"
        source = store.get_source(source_id)
        state = store.get_index_state(source_id)
        if source is None or state is None:
            return action

    document = None
    if source.active and source.current_document_id is not None:
        document = store.get_document(source.current_document_id)
    wanted = (document is not None and document.state == "ready" and document.fetched_url == source.url)

    if not wanted:
        if state.retrieval_state == "present":
            store.mark_withdrawal_pending(source_id)
            return "withdrawn" if _withdraw(store, indexer, source_id) else "withdrawal_failed"
        return action

    fp = fingerprint(source, document)
    if state.retrieval_state == "present" and state.indexed_fingerprint == fp:
        return action
    if state.blocked_fingerprint == fp:
        return _not_indexed(store, indexer, source_id, "redaction_unsafe")
    try:
        text = redactor.redact(document.text)
        title = redactor.redact(source.title)
    except RedactionUnsafe:
        store.mark_blocked(source_id, fp)
        return _not_indexed(store, indexer, source_id, "redaction_unsafe")
    except Exception:  # RedactionFailed, or a redactor that raised something else
        return _not_indexed(store, indexer, source_id, "redaction_failed")

    citation: dict[str, str | int | float | bool | None] = {
        "url": document.fetched_url, "source_id": source.id, "fetched_at": document.fetched_at.isoformat(),
        "content_sha256": document.content_sha256,
    }
    if document.final_url != document.fetched_url:
        citation["final_url"] = document.final_url
    try:
        built = retrieval.Document(
            id=source.id, collection=COLLECTION, source=document.fetched_url, title=title, text=text,
            level=source.level, citation=citation, metadata={"source_id": source.id, "kind": source.kind})
    except Exception:
        return _not_indexed(store, indexer, source_id, "index_failed")

    # Bookkeeping first: from here retrieval may hold text for this source, with no fingerprint until it confirms.
    store.mark_index_attempt(source_id)
    try:
        indexer.index(built)
    except Exception:
        return _not_indexed(store, indexer, source_id, "index_failed")
    store.mark_indexed(source_id, document.id, fp, at)
    return "indexed"
