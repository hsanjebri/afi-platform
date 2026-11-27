"""PostgreSQL storage for audit (schema audit): append-only, one row per dedupe key."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import (
    BigInteger, CheckConstraint, Column, DateTime, Engine, Identity, Index, MetaData, Table, Text,
    UniqueConstraint, select, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import ProgrammingError

from kernel.db import get_engine
from modules.audit.contract import SCHEMA, AuditEvent

metadata = MetaData(schema=SCHEMA)

events = Table(
    "events", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("dedupe_key", Text, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("actor", Text, nullable=False),
    Column("actor_kind", Text, nullable=False),
    Column("module", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("target", Text, nullable=False),
    Column("sources", JSONB, nullable=False),
    Column("calculation", JSONB),
    Column("validation", JSONB),
    Column("details", JSONB, nullable=False),
    UniqueConstraint("dedupe_key", name="uq_audit_events_dedupe_key"),
    CheckConstraint("actor_kind IN ('user', 'agent', 'api_client', 'system')", name="ck_audit_events_actor_kind"),
    Index("ix_audit_events_target_id", "target", "id"),
    Index("ix_audit_events_module_id", "module", "id"),
)

_CHUNK = 1000


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade") from None
        raise


def _to_event(row) -> AuditEvent:
    return AuditEvent.model_validate({
        "id": str(row.id), "dedupe_key": row.dedupe_key, "recorded_at": row.recorded_at, "at": row.at,
        "actor": row.actor, "actor_kind": row.actor_kind, "module": row.module, "action": row.action,
        "target": row.target, "sources": row.sources, "calculation": row.calculation,
        "validation": row.validation, "details": row.details,
    })


class SqlAuditStore:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    def append(self, event: AuditEvent) -> AuditEvent:
        data = event.model_dump(mode="json")
        values = {
            "dedupe_key": data["dedupe_key"], "at": event.at, "actor": data["actor"],
            "actor_kind": data["actor_kind"], "module": data["module"], "action": data["action"],
            "target": data["target"], "sources": data["sources"], "calculation": data["calculation"],
            "validation": data["validation"], "details": data["details"],
        }
        stmt = (pg_insert(events).values(**values)
                .on_conflict_do_nothing(index_elements=["dedupe_key"])
                .returning(events.c.id))
        with _migrated(), self.engine.begin() as conn:
            inserted = conn.execute(stmt).first()
            row = conn.execute(select(events).where(
                events.c.id == inserted.id if inserted else events.c.dedupe_key == event.dedupe_key)).one()
        return _to_event(row)

    def get(self, event_id: int) -> AuditEvent | None:
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(select(events).where(events.c.id == event_id)).first()
        return _to_event(row) if row else None

    def list(self, target: str | None, module: str | None, limit: int) -> list[AuditEvent]:
        stmt = select(events).order_by(events.c.id.desc()).limit(limit)
        if target is not None:
            stmt = stmt.where(events.c.target == target)
        if module is not None:
            stmt = stmt.where(events.c.module == module)
        with _migrated(), self.engine.connect() as conn:
            return [_to_event(r) for r in conn.execute(stmt)]

    def existing(self, keys: list[str]) -> set[str]:
        found: set[str] = set()
        with _migrated(), self.engine.connect() as conn:
            for i in range(0, len(keys), _CHUNK):
                chunk = keys[i:i + _CHUNK]
                found.update(conn.execute(select(events.c.dedupe_key).where(events.c.dedupe_key.in_(chunk)))
                             .scalars())
        return found

    def ping(self) -> dict:
        with _migrated(), self.engine.connect() as conn:
            conn.execute(text(f"SELECT 1 FROM {SCHEMA}.events LIMIT 1"))
        return {"store": "db"}
