"""dalila_sources store: the protocol, the in-memory store with the same semantics, and the shared row builders.

Rows are plain mappings keyed like the columns of `adapters/sql.py`, so both stores build the contract models
through the same functions.
"""
import hashlib
import threading
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from modules.dalila_sources.contract import (
    DecisionConflict,
    DecisionRecord,
    DocumentDetail,
    DocumentNotFound,
    DocumentState,
    DocumentSummary,
    GateFinding,
    Outcome,
    ReasonClass,
    RetrievalAction,
    RetrievalState,
    RunError,
    RunItem,
    RunReport,
    RunStatus,
    SourceSpec,
    SourceStatus,
    Trigger,
)

# Outcomes that mean the fetch itself worked; "failed" counts against the source; "retired" changes neither.
SUCCESS_OUTCOMES = frozenset({"fetched", "unchanged", "flagged", "no_text"})


class DocumentExists(ValueError):
    """A document with the same source and body hash is already stored."""


@dataclass(frozen=True)
class IndexState:
    """What the store records about the retrieval content of one source (not part of the public models)."""

    retrieval_state: RetrievalState
    indexed_fingerprint: str | None
    indexed_document_id: str | None
    blocked_fingerprint: str | None


class SourcesStore(Protocol):
    def run_lock(self) -> AbstractContextManager[bool]: ...
    def lock_held(self) -> bool: ...

    def start_run(self, trigger: Trigger, at: datetime, status: RunStatus = "failed",
                  error: RunError | None = None) -> str: ...
    def add_item(self, run_id: str, item: RunItem) -> None: ...
    def finish_run(self, run_id: str, status: RunStatus, error: RunError | None, at: datetime,
                   counts: Mapping[str, int]) -> None: ...
    def list_runs(self, limit: int) -> list[RunReport]: ...

    def upsert_sources(self, specs: Sequence[SourceSpec], at: datetime) -> None: ...
    def deactivate_missing(self, active_ids: Collection[str], at: datetime) -> list[str]: ...

    def find_document(self, source_id: str, fetched_url: str, body_sha256: str) -> DocumentDetail | None: ...
    def insert_document(self, *, source_id: str, fetched_url: str, body_sha256: str, content_sha256: str,
                        text: str, source_text: str | None, fetched_at: datetime, final_url: str,
                        gate_version: str, findings: Sequence[GateFinding], state: DocumentState,
                        open_findings: Sequence[str]) -> str: ...
    def set_version_state(self, document_id: str, state: DocumentState, findings: Sequence[GateFinding],
                          gate_version: str, source_text: str | None) -> None: ...
    def reflag(self, document_id: str, open_findings: Sequence[str]) -> int: ...
    def set_current(self, source_id: str, document_id: str | None) -> None: ...

    def mark_index_attempt(self, source_id: str) -> None: ...
    def mark_indexed(self, source_id: str, document_id: str, fingerprint: str, at: datetime) -> None: ...
    def mark_withdrawal_pending(self, source_id: str) -> None: ...
    def mark_absent(self, source_id: str) -> None: ...
    def mark_blocked(self, source_id: str, fingerprint: str | None) -> None: ...
    def get_index_state(self, source_id: str) -> IndexState | None: ...

    def record_outcome(self, source_id: str, outcome: Outcome, reason: ReasonClass | None,
                       retrieval: RetrievalAction, http_status: int | None, at: datetime) -> None: ...

    def get_source(self, source_id: str) -> SourceStatus | None: ...
    def list_sources(self) -> list[SourceStatus]: ...
    def sources_needing_reconcile(self) -> list[SourceStatus]: ...
    def pending_withdrawals(self) -> list[SourceStatus]: ...
    def get_document(self, document_id: str) -> DocumentDetail: ...
    def list_documents(self, state: DocumentState | None, limit: int) -> list[DocumentSummary]: ...
    def counts(self) -> dict[str, int]: ...

    def decide(self, document_id: str, decision: str, by: str, at: datetime,
               before_commit: Callable[[DocumentDetail, SourceStatus], str]) -> DocumentDetail: ...


# ---- shared helpers -------------------------------------------------------------------------------------------

def finding_codes(findings: Sequence[GateFinding]) -> list[str]:
    """Distinct finding codes in order of first appearance."""
    return list(dict.fromkeys(f.code for f in findings))


def source_status(row: Mapping[str, Any]) -> SourceStatus:
    return SourceStatus(
        id=row["id"], url=row["url"], kind=row["kind"], title=row["title"], level=row["level"],
        active=row["active"],
        current_document_id=None if row["current_document_id"] is None else str(row["current_document_id"]),
        retrieval_state=row["retrieval_state"],
        indexed_document_id=None if row["indexed_document_id"] is None else str(row["indexed_document_id"]),
        indexed_at=row["indexed_at"], last_outcome=row["last_outcome"], last_reason=row["last_reason"],
        last_retrieval=row["last_retrieval"], last_http_status=row["last_http_status"],
        last_run_at=row["last_run_at"], last_success_at=row["last_success_at"],
        consecutive_failures=row["consecutive_failures"],
    )


def decision_record(row: Mapping[str, Any]) -> DecisionRecord:
    return DecisionRecord(
        review_round=row["review_round"], decision=row["decision"], findings=list(row["findings"]),
        decided_by=row["decided_by"], decided_at=row["decided_at"], audit_event_id=row["audit_event_id"],
    )


def _document_fields(doc: Mapping[str, Any], source: Mapping[str, Any],
                     decisions: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], list[DecisionRecord]]:
    records = [decision_record(d) for d in sorted(decisions, key=lambda d: d["review_round"])]
    doc_id = str(doc["id"])
    return dict(
        id=doc_id, source_id=doc["source_id"], fetched_url=doc["fetched_url"], title=source["title"],
        body_sha256=doc["body_sha256"], content_sha256=doc["content_sha256"], char_count=doc["char_count"],
        fetched_at=doc["fetched_at"], final_url=doc["final_url"], state=doc["state"],
        current=source["current_document_id"] is not None and str(source["current_document_id"]) == doc_id,
        in_retrieval=(source["indexed_document_id"] is not None and str(source["indexed_document_id"]) == doc_id
                      and source["retrieval_state"] != "absent"),
        gate_version=doc["gate_version"], findings=[GateFinding(**f) for f in doc["findings"]],
        review_round=doc["review_round"], open_findings=list(doc["open_findings"]),
        last_decision=records[-1] if records else None,
    ), records


def document_summary(doc: Mapping[str, Any], source: Mapping[str, Any],
                     decisions: Sequence[Mapping[str, Any]]) -> DocumentSummary:
    fields, _ = _document_fields(doc, source, decisions)
    return DocumentSummary(**fields)


def document_detail(doc: Mapping[str, Any], source: Mapping[str, Any],
                    decisions: Sequence[Mapping[str, Any]]) -> DocumentDetail:
    fields, records = _document_fields(doc, source, decisions)
    return DocumentDetail(**fields, text=doc["text"], source_text=doc["source_text"], decisions=records)


def _item_dict(item: RunItem) -> dict[str, Any]:
    return item.model_dump()


def check_decision_allowed(doc: Mapping[str, Any], source: Mapping[str, Any],
                           decisions: Sequence[Mapping[str, Any]]) -> None:
    """Raise the DecisionConflict that applies: round already decided, not flagged, superseded, inactive."""
    if any(d["review_round"] == doc["review_round"] for d in decisions):
        raise DecisionConflict("already_decided")
    if doc["state"] != "flagged":
        raise DecisionConflict("not_flagged")
    if source["current_document_id"] is None or str(source["current_document_id"]) != str(doc["id"]):
        raise DecisionConflict("superseded")
    if not source["active"]:
        raise DecisionConflict("inactive")


def new_id() -> str:
    return str(uuid.uuid4())


def url_sha256(url: str) -> str:
    """The hash that keys a document's link: a URL has no length bound, so the unique key holds its digest."""
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


# ---- in-memory store ------------------------------------------------------------------------------------------

class MemorySourcesStore:
    """Thread-safe store with the semantics of the SQL store; the unit of atomicity is one call under the lock."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._held = False
        self._sources: dict[str, dict[str, Any]] = {}
        self._documents: dict[str, dict[str, Any]] = {}
        self._decisions: list[dict[str, Any]] = []
        self._runs: dict[str, dict[str, Any]] = {}
        self._run_order: list[str] = []
        self._items: dict[str, list[RunItem]] = {}
        self._fingerprints: dict[str, tuple[str | None, str | None]] = {}  # indexed, blocked
        self._fail_commit = False

    def _fail_commit_seam(self) -> None:
        if self._fail_commit:
            raise RuntimeError("commit failed")

    # lock
    @contextmanager
    def run_lock(self) -> Iterator[bool]:
        if not self._run_lock.acquire(blocking=False):
            yield False
            return
        self._held = True
        try:
            yield True
        finally:
            self._held = False
            self._run_lock.release()

    def lock_held(self) -> bool:
        return self._held

    # runs
    def start_run(self, trigger, at, status="failed", error=None) -> str:
        with self._lock:
            run_id = new_id()
            self._runs[run_id] = dict(id=run_id, trigger=trigger, status=status, error=error, started_at=at,
                                      finished_at=None, counts={})
            self._run_order.append(run_id)
            self._items[run_id] = []
            return run_id

    def add_item(self, run_id, item) -> None:
        with self._lock:
            self._items[run_id].append(item)

    def finish_run(self, run_id, status, error, at, counts) -> None:
        with self._lock:
            self._runs[run_id].update(status=status, error=error, finished_at=at, counts=dict(counts))

    def list_runs(self, limit) -> list[RunReport]:
        with self._lock:
            ordered = sorted(self._run_order, key=lambda i: (self._runs[i]["started_at"], self._run_order.index(i)),
                             reverse=True)
            return [RunReport(**self._runs[i], items=list(self._items[i])) for i in ordered[:limit]]

    # sources
    def _pending_unless_absent(self, src: dict[str, Any]) -> None:
        if src["retrieval_state"] != "absent":
            src["retrieval_state"] = "withdrawal_pending"

    def upsert_sources(self, specs, at) -> None:
        with self._lock:
            for spec in specs:
                src = self._sources.get(spec.id)
                if src is None:
                    self._sources[spec.id] = dict(
                        id=spec.id, url=spec.url, kind=spec.kind, title=spec.title, level=spec.level, active=True,
                        current_document_id=None, retrieval_state="absent", indexed_document_id=None,
                        indexed_at=None, last_outcome=None, last_reason=None, last_retrieval=None,
                        last_http_status=None, last_run_at=None, last_success_at=None, consecutive_failures=0,
                        updated_at=at)
                    self._fingerprints[spec.id] = (None, None)
                    continue
                if src["url"] != spec.url:
                    src["url"] = spec.url
                    src["current_document_id"] = None
                    self._pending_unless_absent(src)
                src.update(kind=spec.kind, title=spec.title, level=spec.level, active=True, updated_at=at)

    def deactivate_missing(self, active_ids, at) -> list[str]:
        keep = set(active_ids)
        with self._lock:
            changed = []
            for sid, src in sorted(self._sources.items()):
                if sid in keep:
                    continue
                if src["active"]:
                    changed.append(sid)
                src["active"] = False
                src["updated_at"] = at
                self._pending_unless_absent(src)
            return changed

    # documents
    def find_document(self, source_id, fetched_url, body_sha256) -> DocumentDetail | None:
        digest = url_sha256(fetched_url)
        with self._lock:
            for doc in self._documents.values():
                if (doc["source_id"] == source_id and doc["fetched_url_sha256"] == digest
                        and doc["fetched_url"] == fetched_url and doc["body_sha256"] == body_sha256):
                    return self._detail(doc["id"])
            return None

    def insert_document(self, *, source_id, fetched_url, body_sha256, content_sha256, text, source_text,
                        fetched_at, final_url, gate_version, findings, state, open_findings) -> str:
        with self._lock:
            if source_id not in self._sources:
                raise KeyError(source_id)
            digest = url_sha256(fetched_url)
            if any(d["source_id"] == source_id and d["fetched_url_sha256"] == digest
                   and d["body_sha256"] == body_sha256 for d in self._documents.values()):
                raise DocumentExists("document exists")
            doc_id = new_id()
            self._documents[doc_id] = dict(
                id=doc_id, source_id=source_id, fetched_url=fetched_url, fetched_url_sha256=digest,
                body_sha256=body_sha256, content_sha256=content_sha256, text=text, source_text=source_text, char_count=len(text),
                fetched_at=fetched_at, final_url=final_url, gate_version=gate_version,
                findings=[f.model_dump() for f in findings], state=state, review_round=1,
                open_findings=list(open_findings))
            return doc_id

    def _withdraw_if_current_and_not_ready(self, doc: dict[str, Any]) -> None:
        src = self._sources[doc["source_id"]]
        if src["current_document_id"] == doc["id"] and doc["state"] != "ready":
            self._pending_unless_absent(src)

    def set_version_state(self, document_id, state, findings, gate_version, source_text) -> None:
        with self._lock:
            doc = self._documents[document_id]
            doc.update(state=state, findings=[f.model_dump() for f in findings], gate_version=gate_version,
                       open_findings=finding_codes(findings) if state == "flagged" else [])
            if source_text is not None:
                doc["source_text"] = source_text
            self._withdraw_if_current_and_not_ready(doc)

    def reflag(self, document_id, open_findings) -> int:
        with self._lock:
            doc = self._documents[document_id]
            doc.update(state="flagged", review_round=doc["review_round"] + 1, open_findings=list(open_findings))
            self._withdraw_if_current_and_not_ready(doc)
            return doc["review_round"]

    def set_current(self, source_id, document_id) -> None:
        with self._lock:
            src = self._sources[source_id]
            doc = None
            if document_id is not None:
                doc = self._documents[document_id]
                if doc["source_id"] != source_id:
                    raise ValueError("document belongs to another source")
            src["current_document_id"] = document_id
            if doc is None or doc["state"] != "ready":
                self._pending_unless_absent(src)

    # retrieval bookkeeping
    def mark_index_attempt(self, source_id) -> None:
        with self._lock:
            src = self._sources[source_id]
            if src["retrieval_state"] != "withdrawal_pending":
                src["retrieval_state"] = "present"
            self._fingerprints[source_id] = (None, self._fingerprints[source_id][1])

    def mark_indexed(self, source_id, document_id, fingerprint, at) -> None:
        with self._lock:
            src = self._sources[source_id]
            if src["retrieval_state"] != "withdrawal_pending":
                src["retrieval_state"] = "present"
            src.update(indexed_document_id=document_id, indexed_at=at)
            self._fingerprints[source_id] = (fingerprint, None)

    def mark_withdrawal_pending(self, source_id) -> None:
        with self._lock:
            self._pending_unless_absent(self._sources[source_id])

    def mark_absent(self, source_id) -> None:
        with self._lock:
            self._sources[source_id].update(retrieval_state="absent", indexed_document_id=None, indexed_at=None)
            self._fingerprints[source_id] = (None, self._fingerprints[source_id][1])

    def mark_blocked(self, source_id, fingerprint) -> None:
        with self._lock:
            self._sources[source_id]
            self._fingerprints[source_id] = (self._fingerprints[source_id][0], fingerprint)

    def get_index_state(self, source_id) -> IndexState | None:
        with self._lock:
            src = self._sources.get(source_id)
            if src is None:
                return None
            indexed, blocked = self._fingerprints[source_id]
            return IndexState(src["retrieval_state"], indexed, src["indexed_document_id"], blocked)

    def record_outcome(self, source_id, outcome, reason, retrieval, http_status, at) -> None:
        with self._lock:
            src = self._sources[source_id]
            src.update(last_outcome=outcome, last_reason=reason, last_retrieval=retrieval,
                       last_http_status=http_status, last_run_at=at, updated_at=at)
            if outcome in SUCCESS_OUTCOMES:
                src.update(consecutive_failures=0, last_success_at=at)
            elif outcome == "failed":
                src["consecutive_failures"] += 1

    # reads
    def get_source(self, source_id) -> SourceStatus | None:
        with self._lock:
            src = self._sources.get(source_id)
            return None if src is None else source_status(src)

    def list_sources(self) -> list[SourceStatus]:
        with self._lock:
            return [source_status(s) for _, s in sorted(self._sources.items())]

    def sources_needing_reconcile(self) -> list[SourceStatus]:
        return [s for s in self.list_sources() if s.active or s.retrieval_state != "absent"]

    def pending_withdrawals(self) -> list[SourceStatus]:
        return [s for s in self.list_sources() if s.retrieval_state == "withdrawal_pending"]

    def _detail(self, document_id: str) -> DocumentDetail:
        doc = self._documents[document_id]
        decisions = [d for d in self._decisions if d["document_id"] == document_id]
        return document_detail(doc, self._sources[doc["source_id"]], decisions)

    def get_document(self, document_id) -> DocumentDetail:
        with self._lock:
            if document_id not in self._documents:
                raise DocumentNotFound(document_id)
            return self._detail(document_id)

    def list_documents(self, state, limit) -> list[DocumentSummary]:
        with self._lock:
            docs = [d for d in self._documents.values() if state is None or d["state"] == state]
            docs.sort(key=lambda d: d["fetched_at"], reverse=True)
            return [document_summary(d, self._sources[d["source_id"]],
                                     [x for x in self._decisions if x["document_id"] == d["id"]])
                    for d in docs[:limit]]

    def counts(self) -> dict[str, int]:
        with self._lock:
            docs = list(self._documents.values())
            return {
                "sources": len(self._sources),
                "active_sources": sum(1 for s in self._sources.values() if s["active"]),
                "withdrawal_pending": sum(1 for s in self._sources.values()
                                          if s["retrieval_state"] == "withdrawal_pending"),
                "ready_documents": sum(1 for d in docs if d["state"] == "ready"),
                "flagged_documents": sum(1 for d in docs if d["state"] == "flagged"),
                "rejected_documents": sum(1 for d in docs if d["state"] == "rejected"),
            }

    # decision
    def decide(self, document_id, decision, by, at, before_commit) -> DocumentDetail:
        with self._lock:
            if document_id not in self._documents:
                raise DocumentNotFound(document_id)
            doc = self._documents[document_id]
            src = self._sources[doc["source_id"]]
            decisions = [d for d in self._decisions if d["document_id"] == document_id]
            check_decision_allowed(doc, src, decisions)
            audit_id = before_commit(self._detail(document_id), source_status(src))
            self._fail_commit_seam()
            self._decisions.append(dict(
                document_id=document_id, review_round=doc["review_round"], decision=decision,
                findings=list(doc["open_findings"]), decided_by=by, decided_at=at, audit_event_id=audit_id))
            doc["state"] = "ready" if decision == "confirmed" else "rejected"
            self._withdraw_if_current_and_not_ready(doc)
            return self._detail(document_id)
