"""dalila_semantic contract: concept mapping, committed SPARQL templates and knowledge search for Dalila.

Facts (exact matches, zone codes, tool kinds, SPARQL results) come from code. A decision model only picks among a
closed list of concepts the code shortlisted, and its pick is accepted only at or above MIN_DECISION_PROBABILITY
(R1). Personal data is removed from every string sent to a model, as the last step on the exact payload (R2).
Provider failures degrade to a status and reason codes, never an exception (R4); one ontology version backs every
fact of one answer (R5). Logs and errors carry reason codes only, never visitor text, labels or excerpts.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict

from kernel.data_levels import DataLevel
from kernel.health import ModuleHealth
from modules.dalila_sources import contract as dalila_sources
from modules.language.contract import VarietyCode

SCHEMA = "dalila_semantic"  # PostgreSQL schema owned by this module
CONCEPT_COLLECTION = "dalila_concepts"  # retrieval collection holding the concept documents
DUMP_KNOWLEDGE_COLLECTION = "dalila_knowledge"  # the dump's reviewed knowledge rows, indexed `confidential` (#177)
KNOWLEDGE_COLLECTIONS: tuple[str, ...] = (dalila_sources.COLLECTION, DUMP_KNOWLEDGE_COLLECTION)
KNOWLEDGE_DOCUMENT_PREFIX = "knowledge/"  # document id = f"knowledge/{entry.id}"
DECIDE_TASK = "dalila.concept_decide"
MAX_TEXT_CHARS = 2000
MAX_LOOKUPS = 64
MAX_NGRAM_WORDS = 3
SHORTLIST_HITS = 20
SHORTLIST_SIZE = 8
MAX_DECISION_ROUNDS = 2
MIN_DECISION_PROBABILITY = 0.5
MAX_SUGGESTIONS = 3
MAX_FEATURES = 8
MAX_KNOWLEDGE_K = 10
NONE_OPTION = "aucun de ces concepts"

Reason = Literal[
    "ontology_unavailable", "ontology_not_loaded", "ontology_changed", "concept_index_stale", "index_unavailable",
    "embedding_unavailable", "redaction_failed", "query_refused", "text_truncated", "decision_unavailable",
    "decision_uncertain", "lookups_capped",
]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class MappedConcept(_Model):
    iri: str
    kind: Literal["class", "individual"]
    class_iri: str | None
    class_name: str  # local name of class_iri, or of iri for a class concept
    label: str
    labels: dict[str, str]
    how: Literal["exact", "decided"]
    probability: float | None
    zone_code: int | None
    tool_kind: str | None
    service_category: str | None
    amenity_ids: list[int]


class Suggestion(_Model):
    iri: str
    kind: Literal["class", "individual"]
    class_iri: str | None
    class_name: str
    label: str
    labels: dict[str, str]


class ConceptMapping(_Model):
    status: Literal["ok", "degraded", "unavailable"]
    version: str | None
    matched: list[MappedConcept]
    suggestions: list[Suggestion]
    reasons: list[Reason]


class ZoneSelection(_Model):
    version: str
    features: list[str]
    zone_codes: list[int]
    truncated: bool


class KnowledgePassage(_Model):
    collection: str
    document_id: str
    source: str
    title: str
    excerpt: str  # untrusted data: wrap before any model sees it
    citation: dict
    level: DataLevel  # the document's effective level: a confidential passage goes to a local model only


class KnowledgeResult(_Model):
    status: Literal["ok", "empty", "unavailable"]
    passages: list[KnowledgePassage]
    reasons: list[Reason]


class SyncReport(_Model):
    status: Literal["indexed", "up_to_date", "no_ontology", "busy", "failed"]
    version: str | None
    concepts: int
    documents: int
    skipped: int
    deleted: int
    reason: str | None


class KnowledgeSyncReport(_Model):
    status: Literal["indexed", "up_to_date", "not_imported", "busy", "failed"]
    version: str | None  # sha256 of [import_run_id, sorted (id, content_sha256)]
    documents: int
    deleted: int
    held: dict[str, int]  # rows left out of the index, by reason (copied from the export, plus refused)
    reason: str | None  # source_unavailable | redaction_failed | embedding_unavailable | index_unavailable | state_unavailable


class SemanticError(Exception):
    """Base error; carries a reason code, never text from data or queries."""

    def __init__(self, reason: str = "semantic_error") -> None:
        super().__init__(reason)
        self.reason = reason


class InputRefused(SemanticError):
    """The input is invalid: blank (also after cleaning), too long, or an argument out of range."""


class SemanticUnavailable(SemanticError):
    """A tool step could not be answered (ontology unavailable, not loaded or changed)."""


def map_concepts(text: str, *, variety: VarietyCode | None = None) -> ConceptMapping:
    """Link a visitor's words to ontology concepts.

    Exact label matches are code facts (R5: one ontology version per answer). A decision model only picks among a
    shortlist and is accepted at 0.5 or more (R1); visitor text reaches a model redacted (R2). Raises InputRefused
    only for blank or over-long input (R4); every provider failure becomes a status and reason codes.
    """
    from modules.dalila_semantic import service

    return service.map_concepts(text, variety=variety)


def zones_for(features: list[str]) -> ZoneSelection:
    """Zone codes holding every given feature individual, from a committed SPARQL template run through the ontology.

    Raises InputRefused for a bad feature list and SemanticUnavailable when the ontology cannot answer.
    """
    from modules.dalila_semantic import service

    return service.zones_for(features)


def search_knowledge(question: str, *, k: int = 5) -> KnowledgeResult:
    """Search the knowledge collections by meaning; the question is redacted before embedding (R2).

    Excerpts are untrusted data: wrap them with the guards before any model sees them. Raises InputRefused only
    for blank or over-long input or k out of range (R4).
    """
    from modules.dalila_semantic import service

    return service.search_knowledge(question, k=k)


def sync_concepts(*, force: bool = False) -> SyncReport:
    """Index the loaded ontology's concepts into the concept collection, then record the version (state last)."""
    from modules.dalila_semantic import service

    return service.sync_concepts(force=force)


def sync_knowledge(*, force: bool = False) -> KnowledgeSyncReport:
    """Index the dump's reviewed, redacted knowledge rows at level `confidential`, withdraw the rows that left it.

    The rows come from `dalila_data.list_knowledge_redacted`, which holds back every row a person has not reviewed.
    State is written last. Never raises: a failure is a status and a reason code.
    """
    from modules.dalila_semantic import service

    return service.sync_knowledge(force=force)


def build_decide_request(text: str, candidates: list, redact=None):
    """The exact `dalila.concept_decide` request production sends (the benchmark builds its requests with
    this). `candidates` are ontology `Concept`s; the closed list ends with NONE_OPTION. Returns an inference
    `DecideRequest`. With no `redact` the text must already be free of personal data."""
    from modules.dalila_semantic import decision
    return decision.build_request(text, candidates, redact)


def probe_decide_request():
    """`build_decide_request` on the module's fixed probe: its fingerprint ties a threshold to this prompt."""
    from modules.dalila_semantic import decision
    return decision.probe_request()


def health() -> ModuleHealth:
    """`ok` with the indexed version, `degraded` when the state table is unreadable."""
    from modules.dalila_semantic import service

    return service.health()
