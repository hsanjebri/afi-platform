"""dalila_activities on PostgreSQL: the module's own engine and the SQL store (Core, bound parameters only).

Every write that touches a zone takes the zone lock first, in the same transaction as the write: a row of `zone_locks`
inserted with ON CONFLICT DO NOTHING, then selected FOR UPDATE. The engine hides bound values and drops every log record
below INFO, because DEBUG records of an engine carry result rows and what this module stores is document text.
"""
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.exc import IntegrityError

from kernel.config import get_settings
from modules.dalila_activities.contract import (
    SCHEMA, ActivationResult, ActivityRow, Actor, Confirmation, DocumentNotFound, DocumentRead, NewRow, Page,
    PageSource, ProposedBy, ProposedRow, RowNotFound,
)
from modules.dalila_activities.store import KEPT_STATES, CurrentFingerprint

ENGINE_LOGGING_NAME = "dalila_activities"
POOL_SIZE = 5
MAX_OVERFLOW = 2
POOL_TIMEOUT_S = 30
CONNECT_TIMEOUT_S = 10

metadata = sa.MetaData(schema=SCHEMA)


def _ts() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


def _row_columns() -> list[sa.Column]:
    return [
        sa.Column("zone_code", sa.BigInteger, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("activity_id", sa.Text, nullable=False),
        sa.Column("other_activity_id", sa.Text),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("condition", sa.Text),
        sa.Column("document_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.documents.id"), nullable=False),
        sa.Column("page", sa.Integer, nullable=False),
        sa.Column("quote", sa.Text, nullable=False),
        sa.Column("proposed_by", sa.Text, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", _ts(), nullable=False),
        sa.Column("updated_at", _ts(), nullable=False),
    ]


def _row_checks(suffix: str) -> list[sa.CheckConstraint]:
    return [
        sa.CheckConstraint("kind IN ('activity', 'adjacency')", name=f"ck_{suffix}_kind"),
        sa.CheckConstraint("status IN ('allowed', 'forbidden', 'conditional')", name=f"ck_{suffix}_status"),
        sa.CheckConstraint("proposed_by IN ('pattern', 'person')", name=f"ck_{suffix}_proposed_by"),
        sa.CheckConstraint("(status = 'conditional') = (condition IS NOT NULL)", name=f"ck_{suffix}_condition"),
        sa.CheckConstraint("NOT (kind = 'adjacency' AND status = 'allowed')", name=f"ck_{suffix}_adjacency"),
    ]


zone_locks = sa.Table("zone_locks", metadata, sa.Column("zone_code", sa.BigInteger, primary_key=True,
                                                         autoincrement=False))

documents = sa.Table(
    "documents", metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
    sa.Column("zone_code", sa.BigInteger, nullable=False),
    sa.Column("zone_document_id", sa.BigInteger, nullable=False),
    sa.Column("file_name", sa.Text, nullable=False),
    sa.Column("sha256", sa.Text, nullable=False),
    sa.Column("page_count", sa.Integer, nullable=False),
    sa.Column("read_at", _ts(), nullable=False),
    sa.Column("last_read_at", _ts(), nullable=False),
    sa.Column("current", sa.Boolean, nullable=False),
    sa.Index("uq_documents_zone_document_sha", "zone_document_id", "sha256", unique=True),
    sa.Index("uq_documents_one_current", "zone_document_id", unique=True, postgresql_where=sa.text("current")),
    sa.Index("ix_documents_zone_code", "zone_code", "id"),
)

pages = sa.Table(
    "pages", metadata,
    sa.Column("document_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.documents.id"), nullable=False),
    sa.Column("number", sa.Integer, nullable=False),
    sa.Column("source", sa.Text, nullable=False),
    sa.Column("text", sa.Text, nullable=False),
    sa.PrimaryKeyConstraint("document_id", "number"),
    sa.CheckConstraint("source IN ('text_layer', 'ocr', 'unread')", name="ck_pages_source"),
)

activity_rows = sa.Table(
    "activity_rows", metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
    *_row_columns(),
    sa.Column("state", sa.Text, nullable=False),
    sa.CheckConstraint("state IN ('pending', 'confirmed', 'rejected')", name="ck_activity_rows_state"),
    *_row_checks("activity_rows"),
    sa.Index("ix_activity_rows_zone_code", "zone_code", "id"),
)

confirmations = sa.Table(
    "confirmations", metadata,
    sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
    sa.Column("zone_code", sa.BigInteger, nullable=False),
    sa.Column("state", sa.Text, nullable=False),
    sa.Column("fingerprint", sa.Text, nullable=False),
    sa.Column("vocabulary_fingerprint", sa.Text, nullable=False),
    sa.Column("vocabulary_status", sa.Text, nullable=False),
    sa.Column("row_count", sa.Integer, nullable=False),
    sa.Column("accepted_incomplete", sa.Boolean, nullable=False),
    sa.Column("unread_pages", sa.Integer, nullable=False),
    sa.Column("unread_documents", sa.Integer, nullable=False),
    sa.Column("confirmed_by_id", sa.Text, nullable=False),
    sa.Column("confirmed_by_name", sa.Text, nullable=False),
    sa.Column("confirmed_at", _ts(), nullable=False),
    sa.Column("nonce", sa.Text, nullable=False),
    sa.Column("audit_key", sa.Text, nullable=False),
    sa.CheckConstraint(
        "state IN ('pending_audit', 'active', 'superseded', 'abandoned', 'already_confirmed', 'audit_failed')",
        name="ck_confirmations_state"),
    sa.Index("uq_confirmations_nonce", "nonce", unique=True),
    sa.Index("uq_confirmations_one_active", "zone_code", unique=True, postgresql_where=sa.text("state = 'active'")),
    sa.Index("ix_confirmations_zone_code", "zone_code", "id"),
)

confirmed_rows = sa.Table(
    "confirmed_rows", metadata,
    sa.Column("confirmation_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.confirmations.id"), nullable=False),
    sa.Column("row_id", sa.BigInteger, nullable=False),
    *_row_columns(),
    sa.PrimaryKeyConstraint("confirmation_id", "row_id"),
    *_row_checks("confirmed_rows"),
)

# the columns of a row that an edit may change, and the ones frozen into a snapshot
_EDITABLE = ("kind", "activity_id", "other_activity_id", "status", "condition", "document_id", "page", "quote",
             "proposed_by", "state")
_SNAPSHOT_FIELDS = ("zone_code", "kind", "activity_id", "other_activity_id", "status", "condition", "document_id",
                    "page", "quote", "proposed_by", "version", "created_at", "updated_at")


class _InfoAndAbove(logging.Filter):
    """Drops every record below INFO: DEBUG records of an engine carry result rows (document text)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.INFO


def _quiet_engine_logger() -> None:
    """Filter on this module's engine logger, once; applies before propagation, whatever level is set."""
    engine_logger = logging.getLogger(f"sqlalchemy.engine.Engine.{ENGINE_LOGGING_NAME}")
    if not any(isinstance(f, _InfoAndAbove) for f in engine_logger.filters):
        engine_logger.addFilter(_InfoAndAbove())


def make_engine(url: str | None = None) -> Engine:
    """The module's own engine: no bound value or result row is ever logged."""
    _quiet_engine_logger()
    return create_engine(
        url or get_settings().database_url,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT_S,
        pool_pre_ping=True,
        hide_parameters=True,
        logging_name=ENGINE_LOGGING_NAME,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _take_zone_lock(conn: Connection, zone_code: int) -> None:
    """First statements of every write that touches a zone: the lock row, then the row lock on it."""
    conn.execute(sa.text(f'INSERT INTO "{SCHEMA}".zone_locks (zone_code) VALUES (:z) ON CONFLICT DO NOTHING'),
                 {"z": zone_code})
    conn.execute(sa.text(f'SELECT zone_code FROM "{SCHEMA}".zone_locks WHERE zone_code = :z FOR UPDATE'),
                 {"z": zone_code})


def _document(row: Any) -> DocumentRead:
    return DocumentRead(**{c: row._mapping[c] for c in DocumentRead.model_fields})


def _activity_row(mapping: Any, frozen: bool = False) -> ActivityRow:
    """A live row, or (frozen) a snapshot row: keyed by `row_id`, state `confirmed`."""
    values = {c: mapping[c] for c in _SNAPSHOT_FIELDS}
    if frozen:
        return ActivityRow(id=mapping["row_id"], state="confirmed", **values)
    return ActivityRow(id=mapping["id"], state=mapping["state"], **values)


def _confirmation(row: Any) -> Confirmation:
    return Confirmation(**{c: row._mapping[c] for c in Confirmation.model_fields})


class SqlStore:
    """`ActivityStore` on PostgreSQL. Reads never take the zone lock; every write does, in its own transaction."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    # ------------------------------------------------------------ lock

    @contextmanager
    def zone_lock(self, zone_code: int) -> Iterator[None]:
        """Holds the zone lock in a transaction of its own for the block (used by the lock tests)."""
        with self._engine.begin() as conn:
            _take_zone_lock(conn, zone_code)
            yield

    # ------------------------------------------------------------ shared reads (on a given connection)

    @staticmethod
    def _rows_in(conn: Connection, zone_code: int) -> list[ActivityRow]:
        result = conn.execute(sa.select(activity_rows).where(activity_rows.c.zone_code == zone_code)
                              .order_by(activity_rows.c.id))
        return [_activity_row(r._mapping) for r in result]

    @staticmethod
    def _documents_in(conn: Connection, zone_code: int) -> list[DocumentRead]:
        result = conn.execute(sa.select(documents).where(documents.c.zone_code == zone_code).order_by(documents.c.id))
        return [_document(r) for r in result]

    @staticmethod
    def _confirmation_in(conn: Connection, confirmation_id: int) -> Confirmation | None:
        row = conn.execute(sa.select(confirmations).where(confirmations.c.id == confirmation_id)).first()
        return None if row is None else _confirmation(row)

    @staticmethod
    def _active_in(conn: Connection, zone_code: int) -> Confirmation | None:
        row = conn.execute(sa.select(confirmations).where(confirmations.c.zone_code == zone_code,
                                                          confirmations.c.state == "active")).first()
        return None if row is None else _confirmation(row)

    @staticmethod
    def _set_state(conn: Connection, confirmation_id: int, state: str) -> None:
        conn.execute(sa.update(confirmations).where(confirmations.c.id == confirmation_id).values(state=state))

    # ------------------------------------------------------------ reads

    def get_document(self, document_id: int) -> DocumentRead | None:
        with self._engine.connect() as conn:
            row = conn.execute(sa.select(documents).where(documents.c.id == document_id)).first()
        return None if row is None else _document(row)

    def document_by_sha(self, zone_document_id: int, sha256: str) -> DocumentRead | None:
        with self._engine.connect() as conn:
            row = conn.execute(sa.select(documents).where(documents.c.zone_document_id == zone_document_id,
                                                          documents.c.sha256 == sha256)).first()
        return None if row is None else _document(row)

    def current_document(self, zone_document_id: int) -> DocumentRead | None:
        with self._engine.connect() as conn:
            row = conn.execute(sa.select(documents).where(documents.c.zone_document_id == zone_document_id,
                                                          documents.c.current.is_(True))).first()
        return None if row is None else _document(row)

    def list_documents(self, zone_code: int) -> list[DocumentRead]:
        with self._engine.connect() as conn:
            return self._documents_in(conn, zone_code)

    def pages(self, document_id: int) -> list[Page]:
        with self._engine.connect() as conn:
            result = conn.execute(sa.select(pages).where(pages.c.document_id == document_id).order_by(pages.c.number))
            return [Page(document_id=r.document_id, number=r.number, source=r.source, text=r.text) for r in result]

    def get_page(self, document_id: int, number: int) -> Page | None:
        with self._engine.connect() as conn:
            r = conn.execute(sa.select(pages).where(pages.c.document_id == document_id,
                                                    pages.c.number == number)).first()
        return None if r is None else Page(document_id=r.document_id, number=r.number, source=r.source, text=r.text)

    def get_row(self, row_id: int) -> ActivityRow | None:
        with self._engine.connect() as conn:
            row = conn.execute(sa.select(activity_rows).where(activity_rows.c.id == row_id)).first()
        return None if row is None else _activity_row(row._mapping)

    def list_rows(self, zone_code: int) -> list[ActivityRow]:
        with self._engine.connect() as conn:
            return self._rows_in(conn, zone_code)

    def get_confirmation(self, confirmation_id: int) -> Confirmation | None:
        with self._engine.connect() as conn:
            return self._confirmation_in(conn, confirmation_id)

    def active_confirmation(self, zone_code: int) -> Confirmation | None:
        with self._engine.connect() as conn:
            return self._active_in(conn, zone_code)

    def snapshot(self, confirmation_id: int) -> list[ActivityRow]:
        with self._engine.connect() as conn:
            result = conn.execute(sa.select(confirmed_rows).where(confirmed_rows.c.confirmation_id == confirmation_id)
                                  .order_by(confirmed_rows.c.row_id))
            return [_activity_row(r._mapping, frozen=True) for r in result]

    def ping(self) -> bool:
        try:
            with self._engine.connect() as conn:
                conn.execute(sa.text("SELECT 1"))
            return True
        except Exception:
            return False

    # ------------------------------------------------------------ documents

    def save_extraction(self, zone_code: int, zone_document_id: int, file_name: str, sha256: str,
                        pages_: list[tuple[int, PageSource, str]], rows: list[ProposedRow],
                        at: datetime) -> DocumentRead:
        """One atomic write: older versions stop being current, the new version, its pages and its rows are stored."""
        numbers = [number for number, _, _ in pages_]
        if len(set(numbers)) != len(numbers):
            raise ValueError("page numbers must be unique")
        try:
            with self._engine.begin() as conn:
                _take_zone_lock(conn, zone_code)
                if conn.execute(sa.select(documents.c.id).where(documents.c.zone_document_id == zone_document_id,
                                                                documents.c.sha256 == sha256)).first() is not None:
                    raise ValueError("this version of the document is already stored")
                conn.execute(sa.update(documents).where(documents.c.zone_document_id == zone_document_id,
                                                        documents.c.current.is_(True)).values(current=False))
                document_id = conn.execute(sa.insert(documents).values(
                    zone_code=zone_code, zone_document_id=zone_document_id, file_name=file_name, sha256=sha256,
                    page_count=len(pages_), read_at=at, last_read_at=at, current=True).returning(documents.c.id)
                ).scalar_one()
                if pages_:
                    conn.execute(sa.insert(pages), [
                        {"document_id": document_id, "number": number, "source": source, "text": text}
                        for number, source, text in pages_])
                if rows:
                    conn.execute(sa.insert(activity_rows), [
                        {**{f: getattr(proposed, f) for f in ("kind", "activity_id", "other_activity_id", "status",
                                                              "condition", "page", "quote")},
                         "zone_code": zone_code, "document_id": document_id, "proposed_by": "pattern",
                         "state": "pending", "version": 1, "created_at": at, "updated_at": at}
                        for proposed in rows])
                row = conn.execute(sa.select(documents).where(documents.c.id == document_id)).one()
                return _document(row)
        except IntegrityError as exc:
            raise ValueError("this version of the document is already stored") from exc

    def make_current(self, document_id: int, at: datetime) -> DocumentRead:
        """This version becomes the only current one of its `zone_document_id`; nothing else is written."""
        with self._engine.connect() as conn:
            zone_code = conn.execute(sa.select(documents.c.zone_code).where(documents.c.id == document_id)).scalar()
        if zone_code is None:
            raise DocumentNotFound(str(document_id))
        with self._engine.begin() as conn:
            _take_zone_lock(conn, zone_code)
            zone_document_id = conn.execute(sa.select(documents.c.zone_document_id)
                                            .where(documents.c.id == document_id)).scalar()
            conn.execute(sa.update(documents).where(documents.c.zone_document_id == zone_document_id,
                                                    documents.c.current.is_(True), documents.c.id != document_id)
                         .values(current=False))
            conn.execute(sa.update(documents).where(documents.c.id == document_id)
                         .values(current=True, last_read_at=at))
            return _document(conn.execute(sa.select(documents).where(documents.c.id == document_id)).one())

    # ------------------------------------------------------------ rows

    def insert_row(self, new: NewRow, proposed_by: ProposedBy) -> ActivityRow:
        now = _now()
        with self._engine.begin() as conn:
            _take_zone_lock(conn, new.zone_code)
            zone = conn.execute(sa.select(documents.c.zone_code).where(documents.c.id == new.document_id)).scalar()
            if zone is None or zone != new.zone_code:
                raise DocumentNotFound(str(new.document_id))
            row = conn.execute(sa.insert(activity_rows).values(
                **new.model_dump(), proposed_by=proposed_by, state="pending", version=1, created_at=now,
                updated_at=now).returning(activity_rows)).one()
            return _activity_row(row._mapping)

    def save_row(self, row: ActivityRow, expected_version: int) -> ActivityRow | None:
        """Stores the row with version + 1; `None` when the stored version is not `expected_version`."""
        with self._engine.connect() as conn:
            zone_code = conn.execute(sa.select(activity_rows.c.zone_code).where(activity_rows.c.id == row.id)).scalar()
        if zone_code is None:
            raise RowNotFound(str(row.id))
        with self._engine.begin() as conn:
            _take_zone_lock(conn, zone_code)
            saved = conn.execute(
                sa.update(activity_rows)
                .where(activity_rows.c.id == row.id, activity_rows.c.version == expected_version)
                .values(**{f: getattr(row, f) for f in _EDITABLE}, version=expected_version + 1, updated_at=_now())
                .returning(activity_rows)).first()
            return None if saved is None else _activity_row(saved._mapping)

    # ------------------------------------------------------------ confirmations

    def begin_confirmation(self, zone_code: int, expected_fingerprint: str, current_fingerprint: CurrentFingerprint,
                           vocabulary_fingerprint: str, vocabulary_status: str, actor: Actor,
                           accepted_incomplete: bool, unread_pages: int, unread_documents: int,
                           nonce: str) -> Confirmation | None:
        """Always inserts a new `pending_audit` attempt for `actor`; `None` when the table is not the one expected."""
        with self._engine.begin() as conn:
            _take_zone_lock(conn, zone_code)
            rows = self._rows_in(conn, zone_code)
            if current_fingerprint(rows, self._documents_in(conn, zone_code)) != expected_fingerprint:
                return None
            kept = [r for r in rows if r.state in KEPT_STATES]
            confirmation_id = conn.execute(sa.insert(confirmations).values(
                zone_code=zone_code, state="pending_audit", fingerprint=expected_fingerprint,
                vocabulary_fingerprint=vocabulary_fingerprint, vocabulary_status=vocabulary_status,
                row_count=len(kept), accepted_incomplete=accepted_incomplete, unread_pages=unread_pages,
                unread_documents=unread_documents, confirmed_by_id=actor.id, confirmed_by_name=actor.name,
                confirmed_at=_now(), nonce=nonce, audit_key="").returning(confirmations.c.id)).scalar_one()
            conn.execute(sa.update(confirmations).where(confirmations.c.id == confirmation_id).values(
                audit_key=f"dalila_activities:zone:{zone_code}:confirmation:{confirmation_id}:{nonce}"))
            if kept:
                conn.execute(sa.insert(confirmed_rows), [
                    {"confirmation_id": confirmation_id, "row_id": r.id,
                     **{f: getattr(r, f) for f in _SNAPSHOT_FIELDS}} for r in kept])
            return self._confirmation_in(conn, confirmation_id)

    def activate_confirmation(self, confirmation_id: int,
                              current_fingerprint: CurrentFingerprint) -> tuple[ActivationResult, Confirmation]:
        """Compare-and-set: `not_pending`, `abandoned`, `already_confirmed` or `activated`, decided in that order.

        The state and fingerprint checks and the switch happen in one transaction holding the zone lock."""
        with self._engine.connect() as conn:
            zone_code = conn.execute(sa.select(confirmations.c.zone_code)
                                     .where(confirmations.c.id == confirmation_id)).scalar()
        if zone_code is None:
            raise LookupError(str(confirmation_id))
        with self._engine.begin() as conn:
            _take_zone_lock(conn, zone_code)
            attempt = self._confirmation_in(conn, confirmation_id)
            if attempt is None:
                raise LookupError(str(confirmation_id))
            if attempt.state != "pending_audit":
                return "not_pending", attempt
            if current_fingerprint(self._rows_in(conn, zone_code),
                                   self._documents_in(conn, zone_code)) != attempt.fingerprint:
                self._set_state(conn, confirmation_id, "abandoned")
                return "abandoned", self._confirmation_in(conn, confirmation_id)
            active = self._active_in(conn, zone_code)
            if active is not None and active.fingerprint == attempt.fingerprint:
                self._set_state(conn, confirmation_id, "already_confirmed")
                return "already_confirmed", self._confirmation_in(conn, confirmation_id)
            if active is not None:
                self._set_state(conn, active.id, "superseded")
            self._set_state(conn, confirmation_id, "active")
            conn.execute(
                sa.update(activity_rows)
                .where(activity_rows.c.id == confirmed_rows.c.row_id,
                       confirmed_rows.c.confirmation_id == confirmation_id,
                       activity_rows.c.version == confirmed_rows.c.version, activity_rows.c.state == "pending")
                .values(state="confirmed"))
            return "activated", self._confirmation_in(conn, confirmation_id)

    def fail_confirmation(self, confirmation_id: int) -> None:
        """A `pending_audit` attempt becomes `audit_failed`; an attempt in any other state is left alone."""
        with self._engine.connect() as conn:
            zone_code = conn.execute(sa.select(confirmations.c.zone_code)
                                     .where(confirmations.c.id == confirmation_id)).scalar()
        if zone_code is None:
            return
        with self._engine.begin() as conn:
            _take_zone_lock(conn, zone_code)
            conn.execute(sa.update(confirmations).where(confirmations.c.id == confirmation_id,
                                                        confirmations.c.state == "pending_audit")
                         .values(state="audit_failed"))
