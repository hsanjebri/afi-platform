"""dalila_semantic on PostgreSQL: the one-row state of the concept index and the one-sync-at-a-time lock."""
from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from sqlalchemy import Engine
from sqlalchemy.dialects.postgresql import JSONB, insert

from kernel.db import get_engine
from modules.dalila_semantic.ports import IndexState, StateUnavailable

SCHEMA = "dalila_semantic"
SYNC_LOCK_KEY = 0x53454D414E54  # advisory lock key of the one-sync-at-a-time lock ("SEMANT")
KNOWLEDGE_LOCK_KEY = 0x4B4E4F574C44  # the dump-knowledge sync's own lock ("KNOWLD"), independent of the concept sync

_meta = sa.MetaData(schema=SCHEMA)
concept_index = sa.Table(
    "concept_index", _meta,
    sa.Column("id", sa.SmallInteger, primary_key=True),
    sa.Column("version", sa.Text, nullable=False),
    sa.Column("document_ids", JSONB, nullable=False),
    sa.Column("concepts", sa.Integer, nullable=False),
    sa.Column("documents", sa.Integer, nullable=False),
    sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
)
# Same shape as `concept_index`; the `concepts` column holds the number of knowledge entries indexed.
knowledge_index = sa.Table(
    "knowledge_index", _meta,
    sa.Column("id", sa.SmallInteger, primary_key=True),
    sa.Column("version", sa.Text, nullable=False),
    sa.Column("document_ids", JSONB, nullable=False),
    sa.Column("concepts", sa.Integer, nullable=False),
    sa.Column("documents", sa.Integer, nullable=False),
    sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
)


class SqlStateStore:
    """One-row state and one-sync-at-a-time lock; the table and the lock key pick which sync it serves."""

    def __init__(self, engine: Engine | None = None, *, table: sa.Table = concept_index,
                 lock_key: int = SYNC_LOCK_KEY) -> None:
        self._engine = engine
        self._table = table
        self._lock_key = lock_key

    def _eng(self) -> Engine:
        if self._engine is None:
            self._engine = get_engine()
        return self._engine

    def read(self) -> IndexState | None:
        try:
            with self._eng().connect() as conn:
                row = conn.execute(sa.select(self._table).where(self._table.c.id == 1)).first()
        except Exception:
            raise StateUnavailable("state_unavailable") from None
        if row is None:
            return None
        return IndexState(version=row.version, document_ids=tuple(row.document_ids), concepts=row.concepts,
                          documents=row.documents, synced_at=row.synced_at)

    def write(self, state: IndexState) -> None:
        values = dict(version=state.version, document_ids=list(state.document_ids), concepts=state.concepts,
                      documents=state.documents, synced_at=state.synced_at)
        stmt = insert(self._table).values(id=1, **values)
        stmt = stmt.on_conflict_do_update(index_elements=[self._table.c.id], set_=values)
        try:
            with self._eng().begin() as conn:
                conn.execute(stmt)
        except Exception:
            raise StateUnavailable("state_unavailable") from None

    @contextmanager
    def lock(self) -> Iterator[bool]:
        """Session advisory lock on a dedicated connection held for the block; False when another holds it."""
        try:
            conn = self._eng().connect().execution_options(isolation_level="AUTOCOMMIT")
        except Exception:
            raise StateUnavailable("state_unavailable") from None
        try:
            got = bool(conn.execute(sa.text("SELECT pg_try_advisory_lock(:k)"), {"k": self._lock_key}).scalar())
        except BaseException as exc:
            conn.invalidate()
            conn.close()
            if isinstance(exc, Exception):
                raise StateUnavailable("state_unavailable") from None
            raise
        if not got:
            conn.close()
            yield False
            return
        try:
            yield True
        finally:
            try:
                released = bool(conn.execute(sa.text("SELECT pg_advisory_unlock(:k)"), {"k": self._lock_key}).scalar())
            except Exception:
                released = False
            if not released:
                conn.invalidate()  # closing the session releases the lock
            conn.close()
