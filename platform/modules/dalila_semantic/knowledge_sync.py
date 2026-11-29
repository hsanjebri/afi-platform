"""Dump-knowledge sync: index the reviewed, redacted rows of `dalila_data` at level `confidential`, withdraw the others.

The export already holds back every row a person has not reviewed; this step never widens it. Each document is built
from redacted text, prepared once more on the exact string that will be embedded, and indexed at a hard-coded
`confidential` level (never taken from the entry). State is written last. Logs carry statuses, reason codes and
counts only, never a question, an answer or a keyword.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone

from pydantic import ValidationError

from modules.dalila_data.contract import KnowledgeEntry, KnowledgeExport
from modules.dalila_semantic import textprep
from modules.dalila_semantic.contract import (
    DUMP_KNOWLEDGE_COLLECTION, KNOWLEDGE_DOCUMENT_PREFIX, KnowledgeSyncReport,
)
from modules.dalila_semantic.ports import IndexState, KnowledgeSyncPorts, StateUnavailable
from modules.inference.contract import InferenceError
from modules.retrieval.contract import Document, RetrievalError

log = logging.getLogger("afi.dalila_semantic")

BATCH_SIZE = 64
DELETE_BATCH_SIZE = 500
LEVEL = "confidential"  # hard-coded: a knowledge document is never indexed at another level


def _report(status: str, version: str | None = None, *, documents: int = 0, deleted: int = 0,
            held: dict[str, int] | None = None, reason: str | None = None) -> KnowledgeSyncReport:
    held = {key: count for key, count in (held or {}).items() if count}
    log.info("dalila_semantic knowledge sync status=%s documents=%d deleted=%d held=%s reason=%s",
             status, documents, deleted, held, reason)
    return KnowledgeSyncReport(status=status, version=version, documents=documents, deleted=deleted, held=held,
                               reason=reason)


def _document(entry: KnowledgeEntry, export: KnowledgeExport, redact) -> Document:
    """One confidential document. Raises PrepFailed (reason `blank` or `redaction_failed`)."""
    title = textprep.prepare_payload(entry.question, redact)
    body = entry.answer + ("\n" + entry.keywords if entry.keywords else "")
    text = textprep.prepare_payload(body, redact)  # final pass on the exact text that is embedded
    return Document(
        id=f"{KNOWLEDGE_DOCUMENT_PREFIX}{entry.id}", collection=DUMP_KNOWLEDGE_COLLECTION,
        source=f"dalila_data.chatbot_knowledge#{entry.id}", title=title, text=text, level=LEVEL,
        citation={"table": "chatbot_knowledge", "id": entry.id, "import_run_id": export.import_run_id,
                  "content_sha256": entry.content_sha256, "reviewed_on": entry.reviewed_on.isoformat(),
                  "kind": "internal"},  # AFI's own former answers: not law, not a contract
        metadata={"entry_id": entry.id, "lang": entry.lang})


def _build(export: KnowledgeExport, redact) -> tuple[list[Document], list[KnowledgeEntry], int]:
    """Documents, the entries they came from, and the number of rows refused here (other level, or blank once prepared)."""
    documents: list[Document] = []
    kept: list[KnowledgeEntry] = []
    refused = 0
    for entry in export.entries:
        if entry.level != LEVEL:
            refused += 1
            continue
        try:
            documents.append(_document(entry, export, redact))
        except textprep.PrepFailed as failed:
            if failed.reason != "blank":
                raise
            refused += 1
            continue
        kept.append(entry)
    return documents, kept, refused


def _version(import_run_id: str | None, entries: list[KnowledgeEntry]) -> str:
    pairs = sorted((entry.id, entry.content_sha256) for entry in entries)
    return hashlib.sha256(json.dumps([import_run_id, pairs], separators=(",", ":")).encode("ascii")).hexdigest()


def _run(force: bool, ports: KnowledgeSyncPorts) -> KnowledgeSyncReport:
    try:
        export = ports.export()
    except Exception:  # noqa: BLE001 - the source is down or not migrated: nothing indexed, nothing deleted
        return _report("failed", reason="source_unavailable")
    held: dict[str, int] = dict(export.held)
    if export.import_run_id is None:
        return _report("not_imported", held=held)
    try:
        documents, kept, refused = _build(export, ports.redact)
    except textprep.PrepFailed:
        return _report("failed", held=held, reason="redaction_failed")
    if refused:
        held["refused"] = held.get("refused", 0) + refused
    version = _version(export.import_run_id, kept)
    previous = ports.state.read()
    if previous is not None and previous.version == version and not force:
        return _report("up_to_date", version, documents=previous.documents, held=held)
    for start in range(0, len(documents), BATCH_SIZE):
        ports.index(documents[start:start + BATCH_SIZE])
    new_ids = {document.id for document in documents}
    stale = sorted(set(previous.document_ids) - new_ids) if previous is not None else []
    for start in range(0, len(stale), DELETE_BATCH_SIZE):
        ports.delete_documents(DUMP_KNOWLEDGE_COLLECTION, stale[start:start + DELETE_BATCH_SIZE])
    ports.state.write(IndexState(
        version=version, document_ids=tuple(sorted(new_ids)), concepts=len(kept), documents=len(documents),
        synced_at=datetime.now(timezone.utc)))  # last: only after indexing and withdrawing both succeeded
    return _report("indexed", version, documents=len(documents), deleted=len(stale), held=held)


def sync_knowledge(force: bool = False, ports: KnowledgeSyncPorts | None = None) -> KnowledgeSyncReport:
    if ports is None:
        from modules.dalila_semantic import service

        ports = service.default_knowledge_ports()
    try:
        with ports.state.lock() as held:
            if not held:
                return _report("busy")
            return _run(force, ports)
    except StateUnavailable:
        return _report("failed", reason="state_unavailable")
    except InferenceError:
        return _report("failed", reason="embedding_unavailable")
    except (RetrievalError, ValidationError):
        return _report("failed", reason="index_unavailable")
