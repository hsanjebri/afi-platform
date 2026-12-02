"""PostgreSQL store of the retrieval module: chunks with pgvector embeddings and full-text search.

Every database operation reduces its failure to (operation, driver class name) and raises it after the
`except` block, so no error carries a parameter, a statement or a cause. Nothing is logged here, and the
default engine hides parameters from SQLAlchemy's own statement logging. Imports only `kernel`.
"""
import json
import math
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from sqlalchemy import Column, Computed, Engine, Integer, MetaData, Table, Text, cast, create_engine, text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.types import UserDefinedType

from kernel.config import get_settings
from modules.retrieval.stopwords import content_lexemes

SCHEMA = "retrieval"
Key = tuple[str, int]
Ref = tuple[str, str, int]  # (model_id, model_name, dimensions)

metadata = MetaData(schema=SCHEMA)


def vector_literal(values: Sequence[float]) -> str:
    """The pgvector text literal of `values`; refuses non-finite numbers without echoing any value."""
    out = []
    for x in values:
        f = float(x)
        if not math.isfinite(f):
            raise ValueError("non-finite vector value")
        out.append(repr(f))
    return "[" + ",".join(out) + "]"


class Vector(UserDefinedType):
    """pgvector `vector` without a fixed dimension, bound as a text literal and cast in SQL."""

    cache_ok = True

    def get_col_spec(self, **kw) -> str:
        return "public.vector"

    def bind_processor(self, dialect):
        def process(value):
            if value is None or isinstance(value, str):
                return value
            return vector_literal(value)
        return process

    def bind_expression(self, bindvalue):
        return cast(bindvalue, self)


chunks = Table(
    "chunks", metadata,
    Column("collection", Text, nullable=False, primary_key=True),
    Column("document_id", Text, nullable=False, primary_key=True),
    Column("chunk_index", Integer, nullable=False, primary_key=True),
    Column("source", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("level", Text, nullable=False),
    Column("citation", JSONB, nullable=False),
    Column("metadata", JSONB, nullable=False),
    Column("excerpt", Text, nullable=False),
    Column("embedding", Vector(), nullable=False),
    Column("model_id", Text, nullable=False),
    Column("model_name", Text, nullable=False),
    Column("dimensions", Integer, nullable=False),
    Column("tsv", TSVECTOR, Computed("to_tsvector('simple'::regconfig, title || ' ' || excerpt)", persisted=True)),
)


@dataclass(frozen=True)
class ChunkRecord:
    collection: str
    document_id: str
    chunk_index: int
    source: str
    title: str
    level: str
    citation: dict = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)
    excerpt: str = ""
    embedding: tuple[float, ...] = ()
    model_id: str = ""
    model_name: str = ""
    dimensions: int = 0


@dataclass(frozen=True)
class CollectionProfile:
    levels: frozenset[str]
    refs: frozenset[Ref]
    chunks: int


@dataclass(frozen=True)
class Candidate:
    document_id: str
    chunk_index: int
    value: float


class ModelConflict(Exception):
    """The collection holds chunks of another model reference; carries those references only."""

    def __init__(self, existing: frozenset[Ref]):
        super().__init__(f"collection holds other model references: {sorted(existing)}")
        self.existing = existing


class StoreFailure(Exception):
    """A database operation failed; carries the operation and an exception class name only."""

    def __init__(self, operation: str, error_class: str):
        super().__init__(f"{operation} failed: {error_class}")
        self.operation = operation
        self.error_class = error_class


class TablesMissing(StoreFailure):
    """The retrieval tables do not exist (migrations not run)."""


@lru_cache
def _engine_for(url: str) -> Engine:
    return make_engine(url)


def make_engine(url: str) -> Engine:
    return create_engine(
        url, pool_pre_ping=True, connect_args={"connect_timeout": 3}, hide_parameters=True
    )


def default_engine() -> Engine:
    """The store's own engine for the configured URL (cached per URL)."""
    return _engine_for(get_settings().database_url)


def _failure(operation: str, exc: Exception) -> StoreFailure:
    driver = getattr(exc, "orig", None)
    name = type(driver if driver is not None else exc).__name__
    if name == "UndefinedTable":
        return TablesMissing(operation, name)
    return StoreFailure(operation, name)


def _run(operation: str, fn: Callable[[], Any]) -> Any:
    """Run `fn`; any failure is re-raised as StoreFailure outside the `except` block (no cause, no context)."""
    failure: StoreFailure | None = None
    try:
        return fn()
    except ModelConflict:
        raise
    except Exception as exc:
        failure = _failure(operation, exc)
    raise failure


_SCOPE = (
    "collection = :c AND model_id = :mid AND model_name = :mname AND dimensions = :d "
    "AND metadata @> CAST(:filters AS jsonb)"
)
_COLUMNS = (
    "collection, document_id, chunk_index, source, title, level, citation, metadata, excerpt, "
    "CAST(embedding AS text) AS embedding, model_id, model_name, dimensions"
)


def _scope_params(collection: str, ref: Ref, filters: dict | None) -> dict:
    return {
        "c": collection, "mid": ref[0], "mname": ref[1], "d": ref[2],
        "filters": json.dumps(filters or {}, sort_keys=True),
    }


def _profile(conn, collection: str) -> CollectionProfile:
    rows = conn.execute(
        text(
            "SELECT level, model_id, model_name, dimensions, count(*) FROM retrieval.chunks "
            "WHERE collection = :c GROUP BY level, model_id, model_name, dimensions"
        ),
        {"c": collection},
    ).all()
    return CollectionProfile(
        levels=frozenset(r[0] for r in rows),
        refs=frozenset((r[1], r[2], r[3]) for r in rows),
        chunks=sum(r[4] for r in rows),
    )


def _lock(conn, collection: str) -> None:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('retrieval:' || :c))"), {"c": collection})


class Snapshot:
    """Reads inside one read-only REPEATABLE READ transaction."""

    def __init__(self, conn, collection: str, after_candidates: Callable[[], None] | None):
        self._conn = conn
        self._collection = collection
        self._after_candidates = after_candidates

    def profile(self) -> CollectionProfile:
        return _run("snapshot_profile", lambda: _profile(self._conn, self._collection))

    def vector_candidates(
        self, vector: Sequence[float], ref: Ref, filters: dict | None, limit: int
    ) -> list[Candidate]:
        literal = vector_literal(vector)

        def work():
            rows = self._conn.execute(
                text(
                    "SELECT document_id, chunk_index, embedding <=> CAST(:v AS public.vector) AS value "
                    f"FROM retrieval.chunks WHERE {_SCOPE} "
                    "ORDER BY value ASC, document_id ASC, chunk_index ASC LIMIT :n"
                ),
                {**_scope_params(self._collection, ref, filters), "v": literal, "n": limit},
            ).all()
            return [Candidate(r[0], r[1], float(r[2])) for r in rows]

        return _run("vector_candidates", work)

    def text_candidates(self, query: str, ref: Ref, filters: dict | None, limit: int) -> list[Candidate]:
        def work():
            lexemes = content_lexemes(sorted(
                r[0] for r in self._conn.execute(
                    text("SELECT unnest(tsvector_to_array(to_tsvector('simple', :q)))"), {"q": query}
                )
            ))
            if not lexemes:
                return []
            tsq = " | ".join("'" + x.replace("\\", "\\\\").replace("'", "''") + "'" for x in lexemes)
            rows = self._conn.execute(
                text(
                    "SELECT document_id, chunk_index, ts_rank_cd(tsv, q) AS value "
                    f"FROM retrieval.chunks, to_tsquery('simple', :tsq) AS q WHERE tsv @@ q AND {_SCOPE} "
                    "ORDER BY value DESC, document_id ASC, chunk_index ASC LIMIT :n"
                ),
                {**_scope_params(self._collection, ref, filters), "tsq": tsq, "n": limit},
            ).all()
            return [Candidate(r[0], r[1], float(r[2])) for r in rows]

        return _run("text_candidates", work)

    def fetch(self, keys: Sequence[Key], ref: Ref, filters: dict | None) -> dict[Key, ChunkRecord]:
        if self._after_candidates is not None:
            self._after_candidates()
        if not keys:
            return {}

        def work():
            rows = self._conn.execute(
                text(
                    f"SELECT {_COLUMNS} FROM retrieval.chunks "
                    "JOIN unnest(CAST(:ids AS text[]), CAST(:idx AS integer[])) AS k(kd, ki) "
                    "ON document_id = k.kd AND chunk_index = k.ki "
                    f"WHERE {_SCOPE}"
                ),
                {
                    **_scope_params(self._collection, ref, filters),
                    "ids": [k[0] for k in keys], "idx": [k[1] for k in keys],
                },
            ).all()
            return {(r[1], r[2]): _record(r) for r in rows}

        return _run("fetch", work)


def _record(r) -> ChunkRecord:
    return ChunkRecord(
        collection=r[0], document_id=r[1], chunk_index=r[2], source=r[3], title=r[4], level=r[5],
        citation=r[6], metadata=r[7], excerpt=r[8], embedding=tuple(json.loads(r[9])),
        model_id=r[10], model_name=r[11], dimensions=r[12],
    )


class SqlStore:
    def __init__(self, engine: Engine | None = None):
        self._engine = engine or default_engine()

    def replace(
        self, collection: str, document_ids: Sequence[str], records: Sequence[ChunkRecord], ref: Ref
    ) -> tuple[int, int]:
        rows = [
            {
                "collection": r.collection, "document_id": r.document_id, "chunk_index": r.chunk_index,
                "source": r.source, "title": r.title, "level": r.level, "citation": r.citation,
                "metadata": r.metadata, "excerpt": r.excerpt, "embedding": vector_literal(r.embedding),
                "model_id": r.model_id, "model_name": r.model_name, "dimensions": r.dimensions,
            }
            for r in records
        ]
        ids = list(document_ids)

        def work():
            with self._engine.begin() as conn:
                _lock(conn, collection)
                replaced = conn.execute(
                    text("DELETE FROM retrieval.chunks WHERE collection = :c AND document_id = ANY(CAST(:ids AS text[]))"),
                    {"c": collection, "ids": ids},
                ).rowcount
                existing = _profile(conn, collection).refs
                if any(e != ref for e in existing):
                    raise ModelConflict(existing)
                if rows:
                    conn.execute(chunks.insert(), rows)
                return replaced, len(rows)

        return _run("replace", work)

    def delete(self, collection: str, document_ids: Sequence[str]) -> int:
        ids = list(document_ids)
        if not ids:
            return 0

        def work():
            with self._engine.begin() as conn:
                _lock(conn, collection)
                return conn.execute(
                    text("DELETE FROM retrieval.chunks WHERE collection = :c AND document_id = ANY(CAST(:ids AS text[]))"),
                    {"c": collection, "ids": ids},
                ).rowcount

        return _run("delete", work)

    def profile(self, collection: str) -> CollectionProfile:
        def work():
            with self._engine.connect() as conn:
                return _profile(conn, collection)

        return _run("profile", work)

    @contextmanager
    def snapshot(
        self, collection: str, *, after_candidates: Callable[[], None] | None = None
    ) -> Iterator[Snapshot]:
        def open_snapshot():
            conn = self._engine.connect().execution_options(isolation_level="REPEATABLE READ")
            try:
                conn.begin()
                conn.execute(text("SET TRANSACTION READ ONLY"))
            except BaseException:
                conn.close()
                raise
            return conn

        conn = _run("snapshot_open", open_snapshot)
        try:
            yield Snapshot(conn, collection, after_candidates)
        finally:
            try:
                conn.close()
            except Exception:
                pass
