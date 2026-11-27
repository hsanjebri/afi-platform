"""Retrieval service without a database: a dict-backed stub store and deterministic fake embedders."""
import ast
import logging
import math
from contextlib import contextmanager
from pathlib import Path

import pytest

import modules.retrieval
from kernel.health import ModuleHealth
from modules.inference.contract import NoModelAvailable, PolicyBlocked, TaskSpec
from modules.retrieval import contract
from modules.retrieval.adapters.sql import (
    Candidate, ChunkRecord, CollectionProfile, ModelConflict, StoreFailure, TablesMissing,
)
from modules.retrieval.contract import (
    CollectionChanged, Document, DocumentRefused, EmbeddingModelMismatch, ModelRef, RetrievalError, StoreError,
    StoreNotMigrated,
)
from modules.retrieval.service import Retrieval
from modules.retrieval.tests.fakes import FakeEmbedder, fake_models

MARKER = "zq-marker-9917"
REF = ("fake.bow", "bow-v1", 64)


class StubSnapshot:
    def __init__(self, store, collection, hook):
        self.store, self.collection, self.hook = store, collection, hook

    def _rows(self, ref, filters):
        return [r for r in self.store.records
                if r.collection == self.collection and (r.model_id, r.model_name, r.dimensions) == ref
                and all(r.metadata.get(k) == v for k, v in (filters or {}).items())]

    def profile(self):
        self.store.events.append(("snapshot.profile", id(self)))
        return self.store._profile(self.collection, self.store.snapshot_profile)

    def vector_candidates(self, vector, ref, filters, limit):
        self.store.events.append(("snapshot.vector", id(self)))
        self.store.candidate_queries += 1

        def dist(r):
            dot = sum(a * b for a, b in zip(r.embedding, vector))
            return 1.0 - dot / (math.hypot(*r.embedding) * math.hypot(*vector))

        rows = sorted(self._rows(ref, filters), key=lambda r: (dist(r), r.document_id, r.chunk_index))
        return [Candidate(r.document_id, r.chunk_index, dist(r)) for r in rows[:limit]]

    def text_candidates(self, query, ref, filters, limit):
        self.store.events.append(("snapshot.text", id(self)))
        self.store.candidate_queries += 1
        words = set(query.lower().split())
        rows = [r for r in self._rows(ref, filters) if words & set((r.title + " " + r.excerpt).lower().split())]
        rows.sort(key=lambda r: (r.document_id, r.chunk_index))
        return [Candidate(r.document_id, r.chunk_index, 1.0) for r in rows[:limit]]

    def fetch(self, keys, ref, filters):
        self.store.events.append(("snapshot.fetch", id(self)))
        if self.hook is not None:
            self.hook()
        return {(r.document_id, r.chunk_index): r for r in self._rows(ref, filters) if (r.document_id, r.chunk_index) in keys}


class StubStore:
    def __init__(self):
        self.records: list[ChunkRecord] = []
        self.events: list[tuple] = []
        self.open = 0
        self.candidate_queries = 0
        self.snapshot_profile = None  # when set, the profile the snapshot sees instead of the data
        self.fail_replace: Exception | None = None
        self.replace_calls = 0

    def _profile(self, collection, override=None):
        if override is not None:
            return override
        rows = [r for r in self.records if r.collection == collection]
        return CollectionProfile(
            levels=frozenset(r.level for r in rows),
            refs=frozenset((r.model_id, r.model_name, r.dimensions) for r in rows),
            chunks=len(rows),
        )

    def profile(self, collection):
        self.events.append(("profile", None))
        return self._profile(collection)

    @contextmanager
    def snapshot(self, collection, *, after_candidates=None):
        self.open += 1
        self.events.append(("snapshot.open", None))
        try:
            yield StubSnapshot(self, collection, after_candidates)
        finally:
            self.open -= 1

    def replace(self, collection, document_ids, records, ref):
        self.replace_calls += 1
        if self.fail_replace is not None:
            raise self.fail_replace
        before = len(self.records)
        self.records = [r for r in self.records if not (r.collection == collection and r.document_id in document_ids)]
        replaced = before - len(self.records)
        others = {(r.model_id, r.model_name, r.dimensions) for r in self.records if r.collection == collection}
        if any(o != ref for o in others):
            raise ModelConflict(frozenset(others))
        self.records.extend(records)
        return replaced, len(records)

    def delete(self, collection, document_ids):
        before = len(self.records)
        self.records = [r for r in self.records if not (r.collection == collection and r.document_id in document_ids)]
        return before - len(self.records)


def doc(id="d1", text="alpha beta gamma", **over):
    base = dict(id=id, collection="c", source="src.pdf", title="", text=text, level="public")
    base.update(over)
    return Document(**base)


def build(store=None, embedder=None, models=None, **kw):
    store = store if store is not None else StubStore()
    embedder = embedder or FakeEmbedder()
    models = models if models is not None else fake_models()
    return Retrieval(store=store, embed=embedder, list_models=lambda: models, **kw), store, embedder


# index: refusals


def test_refusal_happens_before_any_embed_call():
    svc, store, emb = build()
    with pytest.raises(DocumentRefused):
        svc.index([doc("a"), doc("b", level="personal")])
    assert emb.calls == 0 and store.replace_calls == 0 and store.records == []


def test_personal_document_refused():
    svc, _, emb = build()
    with pytest.raises(DocumentRefused) as ei:
        svc.index([doc("p", level="personal")])
    assert ei.value.reason == "personal_level" and ei.value.document_id == "p" and ei.value.position == 0
    assert emb.calls == 0


def test_duplicate_ids_refused():
    svc, store, emb = build()
    with pytest.raises(DocumentRefused) as ei:
        svc.index([doc("a"), doc("a")])
    assert ei.value.reason == "duplicate_id" and ei.value.position == 1
    assert emb.calls == 0 and store.records == []


def test_mixed_collections_refused():
    svc, _, emb = build()
    with pytest.raises(DocumentRefused) as ei:
        svc.index([doc("a"), doc("b", collection="other")])
    assert ei.value.reason == "mixed_collections"
    assert emb.calls == 0


def test_empty_list_refused():
    svc, _, emb = build()
    with pytest.raises(DocumentRefused):
        svc.index([])
    assert emb.calls == 0


# index: levels and batching


def test_unlabelled_document_embedded_as_confidential():
    svc, _, emb = build()
    svc.index([doc("a", level=None)])
    assert [r.level for r in emb.requests] == ["confidential"]


def test_one_request_never_mixes_levels():
    svc, store, emb = build()
    docs = [doc("a", level="confidential"), doc("b", level="public"), doc("c", level="internal"),
            doc("d", level="public")]
    svc.index(docs)
    assert [r.level for r in emb.requests] == ["public", "internal", "confidential"]
    assert [len(r.texts) for r in emb.requests] == [2, 1, 1]
    assert {r.document_id: r.level for r in store.records} == {
        "a": "confidential", "b": "public", "c": "internal", "d": "public"}


def long_text(n_chunks):
    # words of 10 chars separated by one space; windows of 1200 chars hold few words
    return " ".join(f"w{i:08d}" for i in range(n_chunks * 140))


def test_batch_of_32_is_one_call_and_33_is_two():
    svc, _, emb = build()
    docs = [doc(f"d{i}", text=f"text {i}") for i in range(32)]
    svc.index(docs)
    assert [len(r.texts) for r in emb.requests] == [32]
    svc2, _, emb2 = build()
    svc2.index([doc(f"d{i}", text=f"text {i}") for i in range(33)])
    assert [len(r.texts) for r in emb2.requests] == [32, 1]


def test_every_request_uses_task_retrieval_embed():
    svc, _, emb = build()
    svc.index([doc(f"d{i}", text=f"t {i}", level="public" if i % 2 else None) for i in range(40)])
    svc.search("t", "c")
    assert emb.calls >= 3 and {r.task for r in emb.requests} == {"retrieval.embed"}


def test_embedded_text_has_title_and_excerpt_is_text_only():
    svc, store, emb = build()
    svc.index([doc("a", title="Article 12", text="body words")])
    assert emb.requests[0].texts == ["Article 12\n\nbody words"]
    assert store.records[0].excerpt == "body words" and store.records[0].title == "Article 12"
    svc.index([doc("b", title="  ", text="body words")])
    assert emb.requests[1].texts == ["body words"]


def test_long_document_is_chunked_in_order_and_citations_copied():
    svc, store, _ = build()
    text = long_text(2)
    report = svc.index([doc("a", text=text, citation={"article": "12", "version": 2}, metadata={"k": 1})])
    assert report.chunks == len(store.records) > 1 and report.replaced_chunks == 0
    assert [r.chunk_index for r in store.records] == list(range(report.chunks))
    assert all(r.citation == {"article": "12", "version": 2} and r.metadata == {"k": 1} for r in store.records)
    assert all(r.excerpt in text for r in store.records)
    assert report.model == ModelRef(model_id="fake.bow", model_name="bow-v1", dimensions=64)


# index: model references and vectors


def test_two_models_in_one_index_call_refused():
    emb = FakeEmbedder()
    served = iter(["fake.bow", "fake.other"])
    original = emb.result

    def alternate(request, vectors, model_id=None):
        return original(request, vectors, next(served))

    emb.result = alternate
    svc, store, _ = build(embedder=emb, models=fake_models() + fake_models("fake.other", "o-v1"))
    with pytest.raises(EmbeddingModelMismatch):
        svc.index([doc("a", level="public"), doc("b", level="internal")])
    assert emb.calls == 2 and store.records == [] and store.replace_calls == 0


def test_unknown_model_id_is_refused():
    svc, store, _ = build(models=fake_models("fake.unlisted", "x"))
    with pytest.raises(EmbeddingModelMismatch):
        svc.index([doc("a")])
    assert store.records == []


def seed(svc, store, *docs):
    svc.index(list(docs) or [doc("a", text="alpha beta")])
    assert store.records


def test_same_id_with_changed_name_is_refused():
    store = StubStore()
    svc, _, _ = build(store=store)
    seed(svc, store, doc("a", text="alpha beta"))
    assert {(r.model_id, r.model_name, r.dimensions) for r in store.records} == {REF}
    renamed, _, emb2 = build(store=store, models=fake_models(name="bow-v2"))
    snapshot = list(store.records)
    with pytest.raises(EmbeddingModelMismatch):
        renamed.search("alpha", "c")
    with pytest.raises(EmbeddingModelMismatch):
        renamed.index([doc("b", text="other")])
    assert store.records == snapshot


def test_invalid_vectors_refused():
    cases = {
        "count": lambda request: [[1.0] * 64],  # one vector for two texts
        "nan": lambda request: [[float("nan")] + [1.0] * 63] * len(request.texts),
        "inf": lambda request: [[math.inf] + [1.0] * 63] * len(request.texts),
        "zero": lambda request: [[0.0] * 64] * len(request.texts),
    }
    for name, make in cases.items():
        emb = FakeEmbedder()
        emb.__class__ = type("Bad", (FakeEmbedder,), {
            "__call__": lambda self, request, make=make: self.result(request, make(request))})
        svc, store, _ = build(embedder=emb)
        with pytest.raises(RetrievalError):
            svc.index([doc("a", text="x"), doc("b", text="y")])
        assert store.records == [] and store.replace_calls == 0, name


# search


def corpus(levels=("public", "public")):
    store = StubStore()
    svc, _, emb = build(store=store)
    svc.index([doc("a", text="alpha beta gamma", level=levels[0], citation={"article": "1"}, metadata={"t": "x"}),
               doc("b", text="delta epsilon zeta", level=levels[1], citation={"article": "2"}, metadata={"t": "y"})])
    emb.requests.clear()
    return svc, store, emb


def test_search_returns_hit_with_source_excerpt_citation_and_model():
    svc, _, _ = corpus()
    hits = svc.search("delta epsilon", "c", 5)
    assert hits[0].document_id == "b" and hits[0].excerpt == "delta epsilon zeta"
    assert hits[0].source == "src.pdf" and hits[0].citation == {"article": "2"} and hits[0].level == "public"
    assert hits[0].model == ModelRef(model_id="fake.bow", model_name="bow-v1", dimensions=64)
    assert [h.document_id for h in svc.search("delta", "c", 1)] == ["b"]
    assert [h.document_id for h in svc.search("alpha delta", "c", 5, filters={"t": "x"})] == ["a"]


def test_query_level_is_collection_highest():
    svc, _, emb = corpus(("public", "confidential"))
    svc.search("alpha", "c")
    assert [r.level for r in emb.requests] == ["confidential"]
    svc2, _, emb2 = corpus(("public", "internal"))
    svc2.search("alpha", "c")
    assert [r.level for r in emb2.requests] == ["internal"]


def test_caller_level_only_raises():
    svc, _, emb = corpus()
    svc.search("alpha", "c", level="internal")
    svc.search("alpha", "c", level="public")
    assert [r.level for r in emb.requests] == ["internal", "public"]
    svc2, _, emb2 = corpus(("confidential", "confidential"))
    svc2.search("alpha", "c", level="public")
    assert [r.level for r in emb2.requests] == ["confidential"]


def test_empty_collection_makes_no_model_call():
    svc, store, emb = build()
    assert svc.search("alpha", "c") == []
    assert emb.calls == 0 and ("snapshot.open", None) not in store.events


def test_search_refused_on_model_id_mismatch():
    svc, store, _ = corpus()
    other = FakeEmbedder(model_id="fake.other")
    renamed, _, _ = build(store=store, embedder=other, models=fake_models("fake.other", "bow-v1"))
    with pytest.raises(EmbeddingModelMismatch) as ei:
        renamed.search("alpha", "c")
    assert ei.value.expected == [ModelRef(model_id="fake.bow", model_name="bow-v1", dimensions=64)]
    assert ei.value.got.model_id == "fake.other"


def test_search_refused_on_dimension_mismatch():
    svc, store, _ = corpus()
    wide, _, _ = build(store=store, embedder=FakeEmbedder(dims=32))
    with pytest.raises(EmbeddingModelMismatch) as ei:
        wide.search("alpha", "c")
    assert ei.value.got.dimensions == 32 and store.candidate_queries == 0


def test_search_refused_when_collection_holds_two_models():
    svc, store, emb = corpus()
    store.records.append(ChunkRecord(
        collection="c", document_id="z", chunk_index=0, source="s", title="", level="public", excerpt="e",
        embedding=(1.0, 0.0), model_id="fake.bow", model_name="bow-v1", dimensions=2))
    with pytest.raises(EmbeddingModelMismatch) as ei:
        svc.search("alpha", "c")
    assert len(ei.value.expected) == 2
    assert emb.calls == 0


def test_search_reads_inside_one_snapshot():
    svc, store, _ = corpus()
    store.events.clear()
    svc.search("alpha", "c")
    snap_events = [e for e in store.events if e[0].startswith("snapshot.") and e[0] != "snapshot.open"]
    assert [e[0] for e in snap_events] == ["snapshot.profile", "snapshot.vector", "snapshot.text", "snapshot.fetch"]
    assert len({e[1] for e in snap_events}) == 1
    assert [e[0] for e in store.events].count("snapshot.open") == 1


def test_no_transaction_open_during_query_embedding():
    store = StubStore()
    emb = FakeEmbedder()
    svc, _, _ = build(store=store, embedder=emb)
    svc.index([doc("a")])
    seen = []
    emb.on_call = lambda request: seen.append(store.open)
    svc.search("alpha", "c")
    assert seen == [0] and store.open == 0
    assert [e[0] for e in store.events].index("profile") < [e[0] for e in store.events].index("snapshot.open")


def test_index_embeds_before_the_store_is_touched():
    store = StubStore()
    emb = FakeEmbedder()
    svc, _, _ = build(store=store, embedder=emb)
    emb.on_call = lambda request: pytest.fail("replace opened before embed") if store.replace_calls else None
    svc.index([doc(f"d{i}", text=f"t {i}") for i in range(40)])
    assert store.replace_calls == 1


def test_stale_level_refused():
    store = StubStore()
    svc, _, _ = build(store=store)
    svc.index([doc("a", level="public")])
    store.snapshot_profile = CollectionProfile(
        levels=frozenset({"public", "confidential"}), refs=frozenset({REF}), chunks=2)
    with pytest.raises(CollectionChanged) as ei:
        svc.search("alpha", "c")
    assert (ei.value.embedded_level, ei.value.current_level) == ("public", "confidential")
    assert store.candidate_queries == 0


def test_snapshot_profile_with_another_reference_is_refused():
    store = StubStore()
    svc, _, _ = build(store=store)
    svc.index([doc("a", level="public")])
    store.snapshot_profile = CollectionProfile(
        levels=frozenset({"public"}), refs=frozenset({("fake.bow", "bow-v2", 64)}), chunks=1)
    with pytest.raises(EmbeddingModelMismatch):
        svc.search("alpha", "c")
    assert store.candidate_queries == 0


def test_after_candidates_hook_is_passed_to_the_snapshot():
    calls = []
    svc, store, _ = build(_after_candidates=lambda: calls.append(1))
    svc.index([doc("a")])
    svc.search("alpha", "c")
    assert calls == [1]


def test_hit_dropped_when_fetch_does_not_return_its_key():
    svc, store, _ = corpus()
    svc._after_candidates = lambda: store.records.__delitem__(0)
    hits = svc.search("alpha delta", "c")
    assert [h.document_id for h in hits] == ["b"]


# errors


def test_policy_blocked_propagates_and_nothing_stored():
    emb = FakeEmbedder()

    def blocked(request):
        raise PolicyBlocked(request.task, "confidential", "internal")

    svc, store, _ = build(embedder=blocked)
    with pytest.raises(PolicyBlocked):
        svc.index([doc("a")])
    assert store.records == [] and store.replace_calls == 0
    gone, _, _ = build(embedder=lambda r: (_ for _ in ()).throw(NoModelAvailable("none")))
    with pytest.raises(NoModelAvailable):
        gone.index([doc("a")])
    _ = emb


@pytest.mark.parametrize("failure,expected", [
    (StoreFailure("replace", "DataError"), StoreError),
    (TablesMissing("replace", "UndefinedTable"), StoreNotMigrated),
])
def test_store_failure_becomes_store_error_without_context(failure, expected):
    svc, store, _ = build()
    store.fail_replace = failure
    with pytest.raises(StoreError) as ei:
        svc.index([doc("a")])
    assert type(ei.value) is expected
    assert (ei.value.operation, ei.value.error_class) == (failure.operation, failure.error_class)
    assert ei.value.__cause__ is None and ei.value.__context__ is None


def test_model_conflict_becomes_embedding_mismatch_without_context():
    svc, store, _ = build()
    store.fail_replace = ModelConflict(frozenset({("fake.old", "o", 8)}))
    with pytest.raises(EmbeddingModelMismatch) as ei:
        svc.index([doc("a")])
    assert ei.value.expected == [ModelRef(model_id="fake.old", model_name="o", dimensions=8)]
    assert ei.value.__cause__ is None and ei.value.__context__ is None


def test_delete_documents_returns_removed_chunks():
    svc, store, _ = corpus()
    assert svc.delete_documents("c", ["a", "missing"]) == 1
    assert [r.document_id for r in store.records] == ["b"]
    assert svc.delete_documents("c", []) == 0


def test_errors_never_carry_text(caplog):
    caplog.set_level(logging.DEBUG)
    errors = []

    def capture(fn):
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        else:
            pytest.fail("expected an error")

    meta = dict(title=MARKER, source=MARKER, citation={MARKER: MARKER}, text=f"{MARKER} body")
    svc, store, emb = build()
    capture(lambda: svc.index([doc("a", level="personal", **meta)]))
    capture(lambda: svc.index([doc("a", **meta), doc("a", **meta)]))
    capture(lambda: svc.index([doc("a", **meta), doc("b", collection="o", **meta)]))
    capture(lambda: build(models=fake_models("fake.unlisted", "x"))[0].index([doc("a", **meta)]))
    svc.index([doc("a", **meta)])
    renamed, _, _ = build(store=store, models=fake_models(name="bow-v2"))
    capture(lambda: renamed.search(MARKER, "c", filters={"k": MARKER}))
    capture(lambda: renamed.index([doc("b", **meta)]))
    store.snapshot_profile = CollectionProfile(frozenset({"confidential"}), frozenset({REF}), 1)
    capture(lambda: svc.search(MARKER, "c", filters={MARKER: MARKER}))
    store.fail_replace = StoreFailure("replace", "DataError")
    capture(lambda: svc.index([doc("c", **meta)]))
    assert len(errors) == 8
    for exc in errors:
        rendered = " ".join([str(exc), repr(exc), repr(exc.args), repr(vars(exc))])
        assert MARKER not in rendered
    assert MARKER not in caplog.text


def test_retrieval_never_calls_generation():
    root = Path(modules.retrieval.__file__).parent
    files = [p for p in root.rglob("*.py") if "tests" not in p.relative_to(root).parts]
    assert files
    banned = {"generate", "stream", "decide"}
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute):
                assert node.attr not in banned, path
            elif isinstance(node, ast.Name):
                assert node.id not in banned, path
            elif isinstance(node, ast.ImportFrom):
                assert not banned & {a.name for a in node.names}, path
            elif isinstance(node, ast.alias):
                assert node.name not in banned, path


# health


def tasks(*names):
    return [TaskSpec(task=n, operation="embed", priority="background", model="fake.bow") for n in names]


def test_health_ok_when_task_registered():
    h = Retrieval(list_tasks=lambda: tasks("proc.embed", "retrieval.embed")).health()
    assert isinstance(h, ModuleHealth) and h.status == "ok" and h.module == "retrieval"
    assert h.db_schema == "retrieval"
    assert h.details == {"embed_task": "retrieval.embed", "embed_task_registered": True}


def test_health_degraded_when_task_missing():
    h = Retrieval(list_tasks=lambda: tasks("proc.embed")).health()
    assert h.status == "degraded" and h.details["embed_task_registered"] is False


def test_health_down_when_registry_fails():
    def boom():
        raise KeyError(MARKER)

    h = Retrieval(list_tasks=boom).health()
    assert h.status == "down" and h.details == {"error": "KeyError"}


def test_health_opens_no_database_connection(monkeypatch):
    from kernel import db
    from modules.retrieval.adapters import sql

    def refuse(*a, **k):
        raise AssertionError("database touched")

    monkeypatch.setattr(sql, "default_engine", refuse)
    monkeypatch.setattr(db, "get_engine", refuse)
    h = Retrieval(store=StubStore(), list_tasks=lambda: tasks("retrieval.embed")).health()
    assert h.status == "ok"
    assert contract.health().status in {"ok", "degraded"}
