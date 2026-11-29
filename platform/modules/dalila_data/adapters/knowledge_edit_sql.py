"""The knowledge edits on PostgreSQL (Core, bound parameters only). Table definitions are frozen in migration 0003."""
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, insert

from kernel.db import get_engine
from modules.dalila_data.contract import SCHEMA, KnowledgeEdit, KnowledgeEditRefused
from modules.dalila_data.knowledge_edit_store import AuditItem

metadata = sa.MetaData(schema=SCHEMA)
_TS = sa.DateTime(timezone=True)

edits = sa.Table(
    "knowledge_edits", metadata,
    sa.Column("edit_id", sa.String(32), primary_key=True),
    sa.Column("entry_id", sa.String(20), nullable=False),
    sa.Column("question", sa.Text, nullable=False),
    sa.Column("answer", sa.Text, nullable=False),
    sa.Column("keywords", JSONB, nullable=False),
    sa.Column("edited_by", sa.String(100), nullable=False),
    sa.Column("edited_at", _TS, nullable=False),
    sa.Column("undone", sa.Boolean, nullable=False),
    sa.Column("undone_by", sa.String(100)),
    sa.Column("undone_at", _TS),
    sa.Column("seq", sa.BigInteger, sa.Identity(), nullable=False),
)
outbox = sa.Table(
    "knowledge_edit_audit", metadata,
    sa.Column("dedupe_key", sa.String(200), primary_key=True),
    sa.Column("seq", sa.BigInteger, sa.Identity(), nullable=False),
    sa.Column("action", sa.String(80), nullable=False),
    sa.Column("at", _TS, nullable=False),
    sa.Column("actor", sa.String(100), nullable=False),
    sa.Column("target", sa.String(80), nullable=False),
    sa.Column("details", JSONB, nullable=False),
    sa.Column("audited", sa.Boolean, nullable=False),
)


def _edit(row) -> KnowledgeEdit:
    return KnowledgeEdit(edit_id=row.edit_id, entry_id=row.entry_id, question=row.question, answer=row.answer,
                         keywords=list(row.keywords), by=row.edited_by, at=row.edited_at, undone=row.undone,
                         undone_by=row.undone_by, undone_at=row.undone_at)


def _outbox_insert(conn, audit: AuditItem) -> None:
    conn.execute(insert(outbox).values(
        dedupe_key=audit.dedupe_key, action=audit.action, at=audit.at, actor=audit.actor, target=audit.target,
        details=audit.details, audited=False).on_conflict_do_nothing(index_elements=["dedupe_key"]))


class SqlEditStore:
    def add(self, edit: KnowledgeEdit, audit: AuditItem) -> None:
        with get_engine().begin() as conn:
            conn.execute(sa.insert(edits).values(
                edit_id=edit.edit_id, entry_id=edit.entry_id, question=edit.question, answer=edit.answer,
                keywords=edit.keywords, edited_by=edit.by, edited_at=edit.at, undone=False))
            _outbox_insert(conn, audit)

    def get(self, edit_id: str) -> KnowledgeEdit | None:
        with get_engine().connect() as conn:
            row = conn.execute(sa.select(edits).where(edits.c.edit_id == edit_id)).first()
        return _edit(row) if row else None

    def list_edits(self, entry_id: str | None, limit: int) -> list[KnowledgeEdit]:
        query = sa.select(edits).order_by(edits.c.seq.desc()).limit(limit)
        if entry_id is not None:
            query = query.where(edits.c.entry_id == entry_id)
        with get_engine().connect() as conn:
            return [_edit(row) for row in conn.execute(query)]

    def undo(self, edit_id: str, by: str, at: datetime, audit: AuditItem) -> KnowledgeEdit:
        with get_engine().begin() as conn:
            row = conn.execute(sa.select(edits).where(edits.c.edit_id == edit_id).with_for_update()).first()
            if row is None:
                raise KnowledgeEditRefused("unknown_edit")
            if row.undone:
                raise KnowledgeEditRefused("already_undone")
            conn.execute(sa.update(edits).where(edits.c.edit_id == edit_id)
                         .values(undone=True, undone_by=by, undone_at=at))
            _outbox_insert(conn, audit)
            row = conn.execute(sa.select(edits).where(edits.c.edit_id == edit_id)).one()
        return _edit(row)

    def active(self) -> dict[str, KnowledgeEdit]:
        with get_engine().connect() as conn:
            rows = conn.execute(sa.select(edits).where(~edits.c.undone).order_by(edits.c.seq)).all()
        return {row.entry_id: _edit(row) for row in rows}  # later rows overwrite earlier ones

    def unaudited(self) -> list[AuditItem]:
        with get_engine().connect() as conn:
            rows = conn.execute(sa.select(outbox).where(~outbox.c.audited).order_by(outbox.c.seq)).all()
        return [AuditItem(dedupe_key=r.dedupe_key, action=r.action, at=r.at, actor=r.actor, target=r.target,
                          details=dict(r.details)) for r in rows]

    def mark_audited(self, dedupe_key: str) -> None:
        with get_engine().begin() as conn:
            conn.execute(sa.update(outbox).where(outbox.c.dedupe_key == dedupe_key).values(audited=True))
