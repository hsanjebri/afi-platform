"""Concept index sync: embed the loaded ontology's concepts into retrieval, then record the version (state last)."""
import logging
from datetime import datetime, timezone

from pydantic import ValidationError

from modules.dalila_ontology.contract import INDIVIDUALS, NAMESPACE, Concept, OntologyError
from modules.dalila_semantic import textprep
from modules.dalila_semantic.contract import CONCEPT_COLLECTION, SyncReport
from modules.dalila_semantic.ports import IndexState, Ports, StateUnavailable
from modules.inference.contract import InferenceError
from modules.retrieval.contract import Document, RetrievalError

log = logging.getLogger("afi.dalila_semantic")

BATCH_SIZE = 64
DELETE_BATCH_SIZE = 500
DOCUMENT_TITLE = "concept"  # fixed, never data: retrieval joins title and text before embedding


def _report(status: str, version: str | None = None, *, concepts: int = 0, documents: int = 0, skipped: int = 0,
            deleted: int = 0, reason: str | None = None) -> SyncReport:
    log.info("dalila_semantic sync status=%s concepts=%d documents=%d skipped=%d deleted=%d reason=%s",
             status, concepts, documents, skipped, deleted, reason)
    return SyncReport(status=status, version=version, concepts=concepts, documents=documents, skipped=skipped,
                      deleted=deleted, reason=reason)


def _local_name(iri: str) -> str | None:
    if iri.startswith(INDIVIDUALS):
        return iri[len(INDIVIDUALS):]
    if iri.startswith(NAMESPACE):
        return "class/" + iri[len(NAMESPACE):]
    return None


def _labels_by_language(concept: Concept) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for lang, text in concept.pref_labels.items():
        grouped.setdefault(lang or "und", []).append(text)
    for label in concept.alt_labels:
        grouped.setdefault(label.lang or "und", []).append(label.text)
    return grouped


def _build_document(concept: Concept, local: str, lang: str, labels: list[str], sha: str,
                    redact) -> Document | None:
    """One document, or None when no label is left. Raises PrepFailed on a redaction failure."""
    kept: list[str] = []
    for label in labels:  # first pass, per piece
        try:
            kept.append(textprep.prepare_payload(label, redact))
        except textprep.PrepFailed as failed:
            if failed.reason != "blank":
                raise
    unique = sorted(set(kept))
    if not unique:
        return None
    try:  # final pass on the exact text that will be embedded, after the join
        text = textprep.prepare_payload("\n".join(unique), redact)
    except textprep.PrepFailed as failed:
        if failed.reason != "blank":
            raise
        return None
    return Document(
        id=f"{local}@{lang}", collection=CONCEPT_COLLECTION, source=concept.iri, title=DOCUMENT_TITLE, text=text,
        level="internal", citation={"iri": concept.iri, "lang": lang}, metadata={"version": sha, "iri": concept.iri})


def _build(concepts: list[Concept], sha: str, redact) -> tuple[list[Document], int, int]:
    documents: list[Document] = []
    skipped = 0
    covered = 0
    for concept in sorted(concepts, key=lambda item: item.iri):
        local = _local_name(concept.iri)
        if local is None:
            continue
        built = 0
        for lang, labels in sorted(_labels_by_language(concept).items()):
            try:
                document = _build_document(concept, local, lang, labels, sha, redact)
            except ValidationError:
                document = None
            if document is None:
                skipped += 1
                continue
            documents.append(document)
            built += 1
        covered += 1 if built else 0
    return documents, covered, skipped


def _run(force: bool, ports: Ports) -> SyncReport:
    try:
        current = ports.version()
    except OntologyError:
        return _report("failed", reason="ontology_unavailable")
    if current is None:
        return _report("no_ontology")
    sha = current.sha256
    previous = ports.state.read()
    if previous is not None and previous.version == sha and not force:
        return _report("up_to_date", sha, concepts=previous.concepts, documents=previous.documents)
    try:
        concepts = ports.concepts()
    except OntologyError:
        return _report("failed", sha, reason="ontology_unavailable")
    try:
        documents, covered, skipped = _build(list(concepts), sha, ports.redact)
    except textprep.PrepFailed:
        return _report("failed", sha, reason="redaction_failed")
    for start in range(0, len(documents), BATCH_SIZE):
        ports.index(documents[start:start + BATCH_SIZE])
    new_ids = {document.id for document in documents}
    stale = sorted(set(previous.document_ids) - new_ids) if previous is not None else []
    for start in range(0, len(stale), DELETE_BATCH_SIZE):
        ports.delete_documents(CONCEPT_COLLECTION, stale[start:start + DELETE_BATCH_SIZE])
    after = ports.version()
    if after is None or after.sha256 != sha:
        return _report("failed", sha, reason="ontology_changed")
    ports.state.write(IndexState(
        version=sha, document_ids=tuple(sorted(new_ids)), concepts=covered, documents=len(documents),
        synced_at=datetime.now(timezone.utc)))
    return _report("indexed", sha, concepts=covered, documents=len(documents), skipped=skipped, deleted=len(stale))


def sync_concepts(force: bool = False, ports: Ports | None = None) -> SyncReport:
    if ports is None:
        from modules.dalila_semantic import service

        ports = service.default_ports()
    try:
        with ports.state.lock() as held:
            if not held:
                return _report("busy")
            return _run(force, ports)
    except StateUnavailable:
        return _report("failed", reason="state_unavailable")
    except OntologyError:
        return _report("failed", reason="ontology_unavailable")
    except InferenceError:
        return _report("failed", reason="embedding_unavailable")
    except (RetrievalError, ValidationError):
        return _report("failed", reason="index_unavailable")
