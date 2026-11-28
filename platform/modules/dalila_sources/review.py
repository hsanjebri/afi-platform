"""dalila_sources human clearance of flagged documents: a person confirms or rejects, the decision is committed
together with its audit entry, and a confirmed document is then indexed under the run lock after a re-check.

Nothing here logs or raises with the text of a document: log lines carry ids, outcome names and exception class
names only.
"""
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from modules.audit import contract as audit
from modules.dalila_sources.contract import (
    DecisionNotRecorded,
    DecisionResult,
    DocumentDetail,
    DocumentSummary,
    IndexOutcome,
    SourceStatus,
    SourcesError,
)
from modules.dalila_sources.indexing import (
    GuardsRedactor,
    Indexer,
    Redactor,
    RetrievalIndexer,
    default_store,
    reconcile_source,
)
from modules.dalila_sources.store import SourcesStore

logger = logging.getLogger(__name__)

_INDEX_OUTCOMES: dict[str, IndexOutcome] = {
    "indexed": "indexed",
    "none": "indexed",  # already held by retrieval under the same fingerprint
    "redaction_failed": "redaction_failed",
    "redaction_unsafe": "redaction_unsafe",
    "index_failed": "index_failed",
}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _summary(detail: DocumentDetail) -> DocumentSummary:
    return DocumentSummary(**detail.model_dump(include=set(DocumentSummary.model_fields)))


def _index_after_confirmation(store: SourcesStore, indexer: Indexer, redactor: Redactor, document_id: str,
                              source_id: str, at: datetime) -> IndexOutcome:
    """Index the confirmed document, only under the run lock and only if it is still the current ready document of
    an active source; a run that holds the lock indexes it itself on its next pass (`deferred`)."""
    with store.run_lock() as acquired:
        if not acquired:
            return "deferred"
        document = store.get_document(document_id)
        source = store.get_source(source_id)
        if (source is None or source.current_document_id != document_id or document.state != "ready"):
            return "superseded"
        if not source.active:
            return "inactive"
        action = reconcile_source(store, indexer, redactor, source_id, at)
        return _INDEX_OUTCOMES.get(action, "index_failed")


def decide_document(document_id: str, decision: str, decided_by: str, *, store: SourcesStore | None = None,
                    indexer: Indexer | None = None, redactor: Redactor | None = None,
                    now: Callable[[], datetime] = _utcnow,
                    _after_commit: Callable[[], None] | None = None) -> DecisionResult:
    if decision not in ("confirmed", "rejected"):
        raise ValueError("decision must be 'confirmed' or 'rejected'")
    if not decided_by or not decided_by.strip():
        raise ValueError("decided_by is required")
    store = store if store is not None else default_store()
    at = now()

    def _audit(detail: DocumentDetail, source: SourceStatus) -> str:
        try:
            event = audit.AuditEvent(
                dedupe_key=f"dalila_sources:{document_id}:{detail.review_round}:{decided_by}:{uuid.uuid4().hex}",
                at=at, actor=decided_by, actor_kind="user", module="dalila_sources",
                action=f"dalila_sources.document.{decision}",
                target=f"dalila_sources:document:{document_id}",
                sources=[audit.SourceRef(kind="web", ref=detail.fetched_url)],
                validation=audit.Validation(by=decided_by, at=at, decision=decision),
                details={"source_id": detail.source_id, "review_round": detail.review_round,
                         "body_sha256": detail.body_sha256, "content_sha256": detail.content_sha256,
                         "gate_version": detail.gate_version, "findings": list(detail.open_findings)})
            stored = audit.record(event)
        except Exception as exc:  # AuditRejected, AuditWriteFailed, an invalid event: the decision is not stored
            logger.warning("dalila_sources decision not recorded: document=%s error=%s", document_id,
                           type(exc).__name__)
            raise DecisionNotRecorded() from None
        if not stored.id:
            raise DecisionNotRecorded()
        return stored.id

    try:
        committed = store.decide(document_id, decision, decided_by, at, _audit)
    except SourcesError:  # DocumentNotFound, DecisionConflict, DecisionNotRecorded from the audit step
        raise
    except Exception as exc:  # the commit failed: nothing was stored, whatever the audit trail holds
        logger.warning("dalila_sources decision not committed: document=%s error=%s", document_id,
                       type(exc).__name__)
        raise DecisionNotRecorded() from None

    # From here the decision is committed: nothing below may raise.
    outcome: IndexOutcome = "not_applicable"
    try:
        if _after_commit is not None:
            _after_commit()
        if decision == "confirmed":
            outcome = _index_after_confirmation(
                store, indexer if indexer is not None else RetrievalIndexer(),
                redactor if redactor is not None else GuardsRedactor(), document_id, committed.source_id, at)
    except Exception as exc:
        outcome = "index_failed" if decision == "confirmed" else "not_applicable"
        logger.warning("dalila_sources indexing after decision failed: document=%s error=%s", document_id,
                       type(exc).__name__)
    try:
        summary = _summary(store.get_document(document_id))
    except Exception:
        summary = _summary(committed)
    return DecisionResult(document=summary, indexed=outcome == "indexed", index_outcome=outcome)
