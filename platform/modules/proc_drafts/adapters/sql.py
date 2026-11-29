"""PostgreSQL storage for proc_drafts (schema proc_drafts): drafts and their history, changed in one transaction."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import (
    BigInteger, CheckConstraint, Column, DateTime, Engine, ForeignKey, Identity, Index, Integer, MetaData, Table,
    Text, and_, insert, select, text, update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError, ProgrammingError

from kernel.db import get_engine
from modules.proc_drafts.contract import SCHEMA, Draft, DraftEvent, DraftKind, DraftStatus

metadata = MetaData(schema=SCHEMA)

drafts = Table(
    "drafts", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("kind", Text, nullable=False),
    Column("target", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("fields", JSONB, nullable=False),
    Column("calculation", JSONB),
    Column("status", Text, nullable=False),
    Column("label", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_by", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("decided_by", Text),
    Column("decided_at", DateTime(timezone=True)),
    Column("decision_note", Text),
    CheckConstraint("status IN ('pending', 'validated', 'discarded')", name="ck_drafts_status"),
    CheckConstraint("kind IN ('reminder_letter', 'penalty_letter', 'opening_checklist', 'opening_minutes', "
                    "'dg_synthesis', 'preparation_checklist', 'weekly_brief', 'formal_notice', "
                    "'dalila_weekly_brief', 'commission_minutes')",
                    name="ck_drafts_kind"),
    Index("ix_drafts_status_id", "status", "id"),
    Index("ix_drafts_target", "target"),
    Index("uq_drafts_one_pending", "kind", "target", unique=True, postgresql_where=text("status = 'pending'")),
)

draft_events = Table(
    "draft_events", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("draft_id", BigInteger, ForeignKey(f"{SCHEMA}.drafts.id"), nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("action", Text, nullable=False),
    Column("actor", Text),
    Column("note", Text),
    Column("version", Integer, nullable=False),
    CheckConstraint("action IN ('created', 'edited', 'validated', 'discarded')", name="ck_draft_events_action"),
    Index("ix_draft_events_draft_id", "draft_id", "id"),
)


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade") from None
        raise


def _to_draft(row) -> Draft:
    return Draft.model_validate({
        "id": row.id, "kind": row.kind, "target": row.target, "title": row.title, "fields": row.fields,
        "calculation": row.calculation, "status": row.status, "label": row.label, "version": row.version,
        "created_by": row.created_by, "created_at": row.created_at, "decided_by": row.decided_by,
        "decided_at": row.decided_at, "decision_note": row.decision_note,
    })


def _to_event(row) -> DraftEvent:
    return DraftEvent(id=row.id, draft_id=row.draft_id, at=row.at, action=row.action, actor=row.actor,
                      note=row.note, version=row.version)


def _event_values(event: DraftEvent, draft_id: int) -> dict:
    return {"draft_id": draft_id, "at": event.at, "action": event.action, "actor": event.actor,
            "note": event.note, "version": event.version}


class SqlDraftStore:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    def _pending(self, conn, kind: str, target: str):
        return conn.execute(select(drafts).where(and_(
            drafts.c.kind == kind, drafts.c.target == target, drafts.c.status == "pending"))).first()

    def insert(self, draft: Draft, event: DraftEvent) -> tuple[Draft, bool]:
        data = draft.model_dump(mode="json")
        values = {k: data[k] for k in ("kind", "target", "title", "fields", "calculation", "status", "label",
                                       "version", "created_by", "decided_by", "decision_note")}
        values.update(created_at=draft.created_at, decided_at=draft.decided_at)
        with _migrated():
            try:
                with self.engine.begin() as conn:
                    existing = self._pending(conn, draft.kind, draft.target)
                    if existing is not None:
                        return _to_draft(existing), False
                    row = conn.execute(insert(drafts).values(**values).returning(*drafts.c)).one()
                    conn.execute(insert(draft_events).values(**_event_values(event, row.id)))
                    return _to_draft(row), True
            except IntegrityError:  # a concurrent insert won the one-pending index: return its row
                with self.engine.connect() as conn:
                    existing = self._pending(conn, draft.kind, draft.target)
                if existing is None:
                    raise
                return _to_draft(existing), False

    def get(self, draft_id: int) -> Draft | None:
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(select(drafts).where(drafts.c.id == draft_id)).first()
        return None if row is None else _to_draft(row)

    def list(self, status: DraftStatus | None, kind: DraftKind | None, target: str | None,
             limit: int) -> list[Draft]:
        stmt = select(drafts)
        if status is not None:
            stmt = stmt.where(drafts.c.status == status)
        if kind is not None:
            stmt = stmt.where(drafts.c.kind == kind)
        if target is not None:
            stmt = stmt.where(drafts.c.target == target)
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(stmt.order_by(drafts.c.id.desc()).limit(limit)).all()
        return [_to_draft(r) for r in rows]

    def save_change(self, updated: Draft, expected_version: int, event: DraftEvent) -> Draft | None:
        data = updated.model_dump(mode="json")
        values = {k: data[k] for k in ("title", "fields", "status", "version", "decided_by", "decision_note")}
        values["decided_at"] = updated.decided_at
        with _migrated(), self.engine.begin() as conn:
            row = conn.execute(
                update(drafts)
                .where(and_(drafts.c.id == updated.id, drafts.c.status == "pending",
                            drafts.c.version == expected_version))
                .values(**values).returning(*drafts.c)).first()
            if row is None:
                return None
            conn.execute(insert(draft_events).values(**_event_values(event, row.id)))
            return _to_draft(row)

    def events(self, draft_id: int) -> list[DraftEvent]:
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(select(draft_events).where(draft_events.c.draft_id == draft_id)
                                .order_by(draft_events.c.id)).all()
        return [_to_event(r) for r in rows]

    def ping(self) -> dict:
        with _migrated(), self.engine.connect() as conn:
            count = conn.execute(select(text("count(*)")).select_from(drafts)).scalar_one()
        return {"store": "db", "drafts": int(count)}
