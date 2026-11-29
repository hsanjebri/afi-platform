"""Shared test fakes for the semantic module: scripted ontology, retrieval, decider and state store."""
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from modules.dalila_ontology.contract import NAMESPACE, Concept, ConceptMatch, Label, OntologyVersion, SelectResult
from modules.dalila_semantic.contract import NONE_OPTION  # noqa: F401  (re-exported for tests)
from modules.dalila_semantic.ports import IndexState, KnowledgeSyncPorts, Ports, StateUnavailable
from modules.inference.contract import CallUsage, Decision
from modules.retrieval.contract import Hit, ModelRef

FAKE_EMAIL = "fake.person@example.invalid"
FAKE_PHONE = "+216 99 000 000"
VERSION_A = "a" * 64
VERSION_B = "b" * 64
_MODEL = ModelRef(model_id="fake-embedder", model_name="fake", dimensions=3)


def normalize(text: str) -> str:
    return " ".join(text.casefold().split())


class FakeOntology:
    """states: list of (OntologyVersion | None, concepts, exact map normalized text -> ConceptMatch list).

    switch_after: {call_count: state_index}; once the total number of calls (version, concepts, match_label,
    select) reaches call_count, the loaded state becomes state_index.
    """

    def __init__(self, states: list[tuple[OntologyVersion | None, list[Concept], dict[str, list[ConceptMatch]]]],
                 switch_after: dict[int, int] | None = None, select_answers: dict[Any, Any] | None = None,
                 error: Exception | None = None) -> None:
        self.states = states
        self.switch_after = dict(switch_after or {})
        self.select_answers = select_answers or {}
        self.error = error
        self.current = 0
        self.calls: list[tuple[str, Any]] = []

    def _tick(self, name: str, arg: Any = None) -> None:
        self.calls.append((name, arg))
        if self.error is not None:
            raise self.error
        target = self.switch_after.get(len(self.calls))
        if target is not None:
            self.current = target

    def count(self, name: str) -> int:
        return sum(1 for call, _ in self.calls if call == name)

    def version(self) -> OntologyVersion | None:
        self._tick("version")
        return self.states[self.current][0]

    def concepts(self) -> list[Concept]:
        self._tick("concepts")
        return list(self.states[self.current][1])

    def match_label(self, text: str) -> list[ConceptMatch]:
        self._tick("match_label", text)
        return list(self.states[self.current][2].get(normalize(text), []))

    def select(self, query: str, bindings: dict[str, Any] | None = None) -> Any:
        self._tick("select", (query, dict(bindings or {})))
        key = (bindings or {}).get("concept")
        answer = self.select_answers.get(key, SelectResult(variables=[], rows=[], truncated=False))
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeRetrieval:
    """hits: {collection: list[Hit] | Exception}; records searches, index batches and deletions."""

    def __init__(self, hits: dict[str, Any] | None = None, error: Exception | None = None) -> None:
        self.hits = hits or {}
        self.error = error
        self.index_error: Exception | None = None
        self.searches: list[tuple[str, str, int, dict | None, Any]] = []
        self.indexed: list[list[Any]] = []
        self.deleted: list[tuple[str, list[str]]] = []

    def search(self, query: str, collection: str, k: int = 5, filters: dict | None = None, level: Any = None) -> list[Hit]:
        self.searches.append((query, collection, k, filters, level))
        if self.error is not None:
            raise self.error
        answer = self.hits.get(collection, [])
        if isinstance(answer, Exception):
            raise answer
        return list(answer)[:k]

    def index(self, documents: list[Any]) -> None:
        if self.index_error is not None:
            raise self.index_error
        self.indexed.append(list(documents))

    def delete_documents(self, collection: str, document_ids: list[str]) -> int:
        self.deleted.append((collection, list(document_ids)))
        return len(document_ids)

    def indexed_texts(self) -> list[str]:
        return [f"{doc.title}\n{doc.text}" for batch in self.indexed for doc in batch]


class FakeDecider:
    """script: list of Decision or exceptions, consumed in order; records the DecideRequests."""

    def __init__(self, script: list[Any] | None = None) -> None:
        self.script = list(script or [])
        self.requests: list[Any] = []

    def decide(self, request: Any) -> Decision:
        self.requests.append(request)
        if not self.script:
            raise AssertionError("FakeDecider script exhausted")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


class FakeStateStore:
    def __init__(self, state: IndexState | None = None, held: bool = False) -> None:
        self.state = state
        self.held = held
        self.unavailable = False
        self.writes: list[IndexState] = []
        self.reads = 0

    def read(self) -> IndexState | None:
        self.reads += 1
        if self.unavailable:
            raise StateUnavailable()
        return self.state

    def write(self, state: IndexState) -> None:
        if self.unavailable:
            raise StateUnavailable()
        self.writes.append(state)
        self.state = state

    @contextmanager
    def lock(self):
        if self.held:
            yield False
            return
        self.held = True
        try:
            yield True
        finally:
            self.held = False


def real_redact(text: str) -> str:
    from modules.guards import contract as guards

    return guards.redact_personal_data(text).text


def failing_redact(text: str) -> str:
    raise RuntimeError("redaction down")


def expanding_redact(text: str, marker: str = "x", placeholder: str = "[EXPANDED]") -> str:
    """Replace each marker character by a longer placeholder, to test lengthening."""
    return text.replace(marker, placeholder)


def make_ports(*, ontology: FakeOntology | None = None, retrieval: FakeRetrieval | None = None,
               decider: FakeDecider | None = None, state: FakeStateStore | None = None,
               redact: Callable[[str], str] = real_redact, **overrides: Any) -> Ports:
    ontology = ontology or FakeOntology([(None, [], {})])
    retrieval = retrieval or FakeRetrieval()
    decider = decider or FakeDecider()
    fields: dict[str, Any] = dict(
        version=ontology.version, concepts=ontology.concepts, match_label=ontology.match_label,
        select=ontology.select, search=retrieval.search, index=retrieval.index,
        delete_documents=retrieval.delete_documents, decide=decider.decide, redact=redact,
        state=state or FakeStateStore(),
    )
    fields.update(overrides)
    return Ports(**fields)


class FakeExport:
    """Stands for dalila_data.list_knowledge_redacted: returns the given export, or raises."""

    def __init__(self, export: Any = None, error: Exception | None = None) -> None:
        self.export, self.error, self.calls = export, error, 0

    def __call__(self) -> Any:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.export


def make_knowledge_ports(*, export: FakeExport | None = None, retrieval: FakeRetrieval | None = None,
                         state: FakeStateStore | None = None, redact: Callable[[str], str] = real_redact,
                         **overrides: Any) -> KnowledgeSyncPorts:
    retrieval = retrieval or FakeRetrieval()
    fields: dict[str, Any] = dict(
        export=export or FakeExport(), index=retrieval.index, delete_documents=retrieval.delete_documents,
        redact=redact, state=state or FakeStateStore())
    fields.update(overrides)
    return KnowledgeSyncPorts(**fields)


def knowledge_entry(entry_id: int = 1, *, question: str = "Quelle surface ?", answer: str = "Cinq cents metres.",
                    keywords: str | None = "surface", **overrides: Any) -> Any:
    from datetime import date

    from modules.dalila_data.contract import KnowledgeEntry

    values: dict[str, Any] = dict(
        id=entry_id, lang="fr", question=question, answer=answer, keywords=keywords, updated_at=None,
        content_sha256=f"{entry_id:064x}", removed={}, reviewed_on=date(2026, 12, 1))
    values.update(overrides)
    return KnowledgeEntry(**values)


def knowledge_export(*entries: Any, run: str | None = "run-1", held: dict[str, int] | None = None) -> Any:
    from modules.dalila_data.contract import KnowledgeExport

    return KnowledgeExport(import_run_id=run, entries=list(entries), held=held or {})


def version(sha: str = VERSION_A) -> OntologyVersion:
    return OntologyVersion(sha256=sha, source_import_run=None)


def concept(local: str = "Lot", *, fr: str | None = "terrain", kind: str = "class", class_iri: str | None = None,
            alt: list[tuple[str, str | None]] | None = None, zone_code: int | None = None,
            tool_kind: str | None = None, service_category: str | None = None,
            amenity_ids: list[int] | None = None, pref_labels: dict[str, str] | None = None) -> Concept:
    labels = pref_labels if pref_labels is not None else ({"fr": fr} if fr is not None else {})
    return Concept(
        iri=NAMESPACE + local, kind=kind, class_iri=class_iri, pref_labels=labels,
        alt_labels=[Label(text=text, lang=lang) for text, lang in (alt or [])], zone_code=zone_code,
        tool_kind=tool_kind, service_category=service_category, amenity_ids=amenity_ids or [],
    )


def match(item: Concept) -> ConceptMatch:
    return ConceptMatch(iri=item.iri, kind=item.kind, class_iri=item.class_iri)


def hit(iri: str, *, collection: str = "dalila_concepts", document_id: str | None = None, score: float = 1.0,
        title: str = "", excerpt: str = "excerpt", source: str = "fake-source",
        level: str = "internal") -> Hit:
    return Hit(
        collection=collection, document_id=document_id or iri, chunk_index=0, source=source, title=title,
        excerpt=excerpt, score=score, level=level, citation={}, model=_MODEL,
    )


def decision(choice: str, probabilities: dict[str, float], task: str = "dalila.concept_decide") -> Decision:
    """A valid Decision: probabilities are scaled to sum to 1 (the contract checks it), usage carries a trace id."""
    total = sum(probabilities.values())
    scaled = {k: v / total for k, v in probabilities.items()} if total > 0 else probabilities
    return Decision(
        task=task, choice=choice, probabilities=scaled,
        usage=CallUsage(provider="ollama", model="fake", latency_ms=0, trace_id="fake-trace"),
    )


def index_state(version_sha: str = VERSION_A, ids: tuple[str, ...] = (), concepts: int = 0) -> IndexState:
    return IndexState(version=version_sha, document_ids=ids, concepts=concepts, documents=len(ids),
                      synced_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
