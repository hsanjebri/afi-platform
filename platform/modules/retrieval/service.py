"""retrieval implementation: validation, chunking, embedding through `inference`, storage and hybrid search.

Errors and logs carry ids, positions, counts, model references and class names, never content. This module
never calls a generating operation of the inference contract.
"""
import math
from collections.abc import Callable
from typing import Any, TypeVar

from kernel.data_levels import DATA_LEVELS, DataLevel, highest_level
from kernel.health import ModuleHealth
from modules.inference import contract as inference
from modules.inference.contract import EmbedRequest, EmbedResult
from modules.retrieval import fusion
from modules.retrieval.adapters.sql import ChunkRecord, ModelConflict, SqlStore, StoreFailure, TablesMissing
from modules.retrieval.chunking import chunk_text
from modules.retrieval.contract import (
    EMBED_TASK, SCHEMA, CitationValue, CollectionChanged, Document, DocumentRefused, EmbeddingModelMismatch, Hit,
    IndexReport, ModelRef, RetrievalError, StoreError, StoreNotMigrated,
)

BATCH_SIZE = 32
T = TypeVar("T")


def _refs(refs) -> list[ModelRef]:
    return [ModelRef(model_id=i, model_name=n, dimensions=d) for i, n, d in sorted(refs)]


def _guard(fn: Callable[[], T]) -> T:
    """Run a store operation; store errors become retrieval errors raised outside the `except` block."""
    error: RetrievalError | None = None
    try:
        return fn()
    except ModelConflict as exc:
        error = EmbeddingModelMismatch(expected=_refs(exc.existing), got=None)
    except TablesMissing as exc:
        error = StoreNotMigrated(exc.operation, exc.error_class)
    except StoreFailure as exc:
        error = StoreError(exc.operation, exc.error_class)
    raise error


def _valid_vectors(result: EmbedResult, count: int) -> int:
    """Check one embed result; returns the dimension."""
    vectors = result.vectors
    if len(vectors) != count:
        raise RetrievalError(f"embedding returned {len(vectors)} vectors for {count} texts")
    dims = {len(v) for v in vectors}
    if len(dims) != 1 or 0 in dims:
        raise RetrievalError("embedding vectors have inconsistent or empty dimensions")
    for v in vectors:
        if not all(math.isfinite(x) for x in v):
            raise RetrievalError("embedding vector holds a non-finite value")
        if not any(x != 0.0 for x in v):
            raise RetrievalError("embedding vector has zero norm")
    return dims.pop()


class Retrieval:
    def __init__(self, store=None, embed=None, list_models=None, list_tasks=None, _after_candidates=None):
        self._store_arg = store
        self._embed = embed
        self._list_models = list_models
        self._list_tasks = list_tasks
        self._after_candidates = _after_candidates

    @property
    def store(self):
        return self._store_arg if self._store_arg is not None else SqlStore()

    def _call_embed(self, request: EmbedRequest) -> EmbedResult:
        return (self._embed or inference.embed)(request)

    def _models(self):
        return (self._list_models or inference.list_models)()

    def _reference(self, usage_models: list[tuple[str, int]]) -> tuple[str, str, int]:
        """The single model reference of a set of embed calls: (id, provider-side name, dimensions)."""
        distinct = set(usage_models)
        if len(distinct) != 1:
            got = [ModelRef(model_id=i, model_name="", dimensions=d) for i, d in sorted(distinct)]
            raise EmbeddingModelMismatch(expected=None, got=got)
        model_id, dims = distinct.pop()
        names = {m.id: m.name for m in self._models()}
        if model_id not in names:
            raise EmbeddingModelMismatch(
                expected=None, got=ModelRef(model_id=model_id, model_name="", dimensions=dims)
            )
        return (model_id, names[model_id], dims)

    # index

    def index(self, documents: list[Document]) -> IndexReport:
        if not isinstance(documents, list) or not documents:
            raise DocumentRefused("empty_batch")
        seen: set[str] = set()
        for position, d in enumerate(documents):
            if not isinstance(d, Document):
                raise DocumentRefused("not_a_document", position=position)
            if d.collection != documents[0].collection:
                raise DocumentRefused("mixed_collections", document_id=d.id, position=position)
            if d.id in seen:
                raise DocumentRefused("duplicate_id", document_id=d.id, position=position)
            seen.add(d.id)
            if d.data_level() == "personal":
                raise DocumentRefused("personal_level", document_id=d.id, position=position)
        collection = documents[0].collection

        items = []  # (document position, chunk index, span text, text to embed)
        for position, d in enumerate(documents):
            for span in chunk_text(d.text):
                embedded = f"{d.title}\n\n{span.text}" if d.title.strip() else span.text
                items.append((position, span.index, span.text, embedded))
        vectors: dict[tuple[int, int], tuple[float, ...]] = {}
        usages: list[tuple[str, int]] = []
        for level in DATA_LEVELS:
            group = [it for it in items if documents[it[0]].data_level() == level]
            for start in range(0, len(group), BATCH_SIZE):
                batch = group[start:start + BATCH_SIZE]
                result = self._call_embed(
                    EmbedRequest(task=EMBED_TASK, texts=[it[3] for it in batch], level=level)
                )
                dims = _valid_vectors(result, len(batch))
                usages.append((result.usage.model, dims))
                for it, vec in zip(batch, result.vectors):
                    vectors[(it[0], it[1])] = tuple(float(x) for x in vec)
        ref = self._reference(usages)

        records = [
            ChunkRecord(
                collection=collection, document_id=documents[pos].id, chunk_index=idx,
                source=documents[pos].source, title=documents[pos].title, level=documents[pos].data_level(),
                citation=dict(documents[pos].citation), metadata=dict(documents[pos].metadata),
                excerpt=excerpt, embedding=vectors[(pos, idx)],
                model_id=ref[0], model_name=ref[1], dimensions=ref[2],
            )
            for pos, idx, excerpt, _ in items
        ]
        ids = [d.id for d in documents]
        replaced, inserted = _guard(lambda: self.store.replace(collection, ids, records, ref))
        return IndexReport(
            collection=collection, documents=len(documents), chunks=inserted, replaced_chunks=replaced,
            model=ModelRef(model_id=ref[0], model_name=ref[1], dimensions=ref[2]),
        )

    # search

    def search(
        self, query: str, collection: str, k: int = 5, filters: dict[str, CitationValue] | None = None,
        level: DataLevel | None = None,
    ) -> list[Hit]:
        store = self.store
        profile = _guard(lambda: store.profile(collection))
        if profile.chunks == 0:
            return []
        if len(profile.refs) > 1:
            raise EmbeddingModelMismatch(expected=_refs(profile.refs), got=None)
        levels: list[Any] = list(profile.levels)
        if level is not None:
            levels.append(level)
        query_level = highest_level(levels)

        result = self._call_embed(EmbedRequest(task=EMBED_TASK, texts=[query], level=query_level))
        dims = _valid_vectors(result, 1)
        ref = self._reference([(result.usage.model, dims)])
        vector = result.vectors[0]
        model = ModelRef(model_id=ref[0], model_name=ref[1], dimensions=ref[2])
        limit = max(4 * k, 20)

        def run() -> list[Hit]:
            with store.snapshot(collection, after_candidates=self._after_candidates) as snap:
                current = snap.profile()
                if current.chunks == 0:
                    return []
                if current.refs != {ref}:
                    raise EmbeddingModelMismatch(expected=_refs(current.refs), got=model)
                current_level = highest_level(list(current.levels))
                if DATA_LEVELS.index(current_level) > DATA_LEVELS.index(query_level):
                    raise CollectionChanged(query_level, current_level)
                vector_hits = snap.vector_candidates(vector, ref, filters, limit)
                text_hits = snap.text_candidates(query, ref, filters, limit)
                fused = fusion.rrf([
                    [(c.document_id, c.chunk_index) for c in vector_hits],
                    [(c.document_id, c.chunk_index) for c in text_hits],
                ])[:k]
                records = snap.fetch([key for key, _ in fused], ref, filters)
            hits = []
            for key, score in fused:
                rec = records.get(key)
                if rec is None:
                    continue
                hits.append(Hit(
                    collection=rec.collection, document_id=rec.document_id, chunk_index=rec.chunk_index,
                    source=rec.source, title=rec.title, excerpt=rec.excerpt, score=score, level=rec.level,
                    citation=rec.citation, model=model,
                ))
            return hits

        return _guard(run)

    def delete_documents(self, collection: str, document_ids: list[str]) -> int:
        return _guard(lambda: self.store.delete(collection, document_ids))

    def health(self) -> ModuleHealth:
        error: str | None = None
        tasks = []
        try:
            tasks = (self._list_tasks or inference.list_tasks)()
        except Exception as exc:
            error = type(exc).__name__
        if error is not None:
            return ModuleHealth(module="retrieval", status="down", db_schema=SCHEMA, details={"error": error})
        registered = any(t.task == EMBED_TASK for t in tasks)
        return ModuleHealth(
            module="retrieval", status="ok" if registered else "degraded", db_schema=SCHEMA,
            details={"embed_task": EMBED_TASK, "embed_task_registered": registered},
        )


def index(documents):
    return Retrieval().index(documents)


def search(query, collection, k, filters, level):
    return Retrieval().search(query, collection, k, filters, level)


def delete_documents(collection, document_ids):
    return Retrieval().delete_documents(collection, document_ids)


def health() -> ModuleHealth:
    return Retrieval().health()
