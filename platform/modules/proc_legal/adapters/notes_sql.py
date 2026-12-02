"""PostgreSQL store of internal notes and amendment links (SQLAlchemy Core), append-only.

The migration proc_legal_0003 holds a frozen copy of these definitions. Triggers refuse UPDATE, DELETE and TRUNCATE.
No SQL parameter is logged.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import (
    BigInteger, CheckConstraint, Column, Date, DateTime, Engine, Identity, Index, MetaData, Table, Text, func,
    select,
)
from sqlalchemy.exc import ProgrammingError

from kernel.db import get_engine
from modules.proc_legal.contract import SCHEMA, AmendmentLink, InternalNote

metadata = MetaData(schema=SCHEMA)

internal_notes = Table(
    "internal_notes", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("note_id", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("received_on", Date),
    Column("text_ref", Text),
    Column("text_hash", Text),
    Column("recorded_by", Text, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_internal_notes_note_id", "note_id"),
)

amendment_links = Table(
    "amendment_links", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("text_id", Text, nullable=False),
    Column("from_version", Text, nullable=False),
    Column("to_version", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("recorded_by", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("kind IN ('amends', 'repeals', 'supersedes')", name="ck_amendment_links_kind"),
    Index("ix_amendment_links_text_id", "text_id"),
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


def _to_note(row) -> InternalNote:
    return InternalNote(note_id=row.note_id, title=row.title, received_on=row.received_on, text_ref=row.text_ref,
                        text_hash=row.text_hash, recorded_by=row.recorded_by, recorded_at=row.recorded_at,
                        revision=row.id)


def _to_link(row) -> AmendmentLink:
    return AmendmentLink(text_id=row.text_id, from_version=row.from_version, to_version=row.to_version,
                         kind=row.kind, recorded_by=row.recorded_by, at=row.at, link_id=row.id)


class SqlNoteStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine

    @property
    def engine(self) -> Engine:
        return self._engine if self._engine is not None else get_engine()

    def add_note(self, note: InternalNote) -> InternalNote:
        values = {"note_id": note.note_id, "title": note.title, "received_on": note.received_on,
                  "text_ref": note.text_ref, "text_hash": note.text_hash, "recorded_by": note.recorded_by}
        t = internal_notes
        with _migrated(), self.engine.begin() as conn:
            row = conn.execute(t.insert().values(**values).returning(t)).one()
        return _to_note(row)

    def latest_note(self, note_id: str) -> InternalNote | None:
        t = internal_notes
        with _migrated(), self.engine.connect() as conn:
            row = conn.execute(select(t).where(t.c.note_id == note_id).order_by(t.c.id.desc()).limit(1)).first()
        return _to_note(row) if row else None

    def list_notes(self) -> list[InternalNote]:
        t = internal_notes
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(select(t).order_by(t.c.id)).all()
        latest: dict[str, InternalNote] = {}
        for row in rows:
            latest[row.note_id] = _to_note(row)
        return [latest[key] for key in sorted(latest)]

    def add_amendment(self, link: AmendmentLink) -> AmendmentLink:
        values = {"text_id": link.text_id, "from_version": link.from_version, "to_version": link.to_version,
                  "kind": link.kind, "recorded_by": link.recorded_by}
        t = amendment_links
        with _migrated(), self.engine.begin() as conn:
            row = conn.execute(t.insert().values(**values).returning(t)).one()
        return _to_link(row)

    def amendments(self, text_id: str | None = None) -> list[AmendmentLink]:
        t = amendment_links
        stmt = select(t)
        if text_id is not None:
            stmt = stmt.where(t.c.text_id == text_id)
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(stmt.order_by(t.c.id)).all()
        return [_to_link(r) for r in rows]
