"""PostgreSQL storage for proc_watch (schema proc_watch): items, change notes and runs, each write in its own
transaction. The triggers of the migration refuse deletes, truncates and changes to decided items; their refusal
reaches the caller as StoreRefused."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import psycopg.errors
from sqlalchemy import (
    BigInteger, CheckConstraint, Column, Date, DateTime, Engine, ForeignKey, Identity, Index, Integer, MetaData,
    Table, Text, UniqueConstraint, and_, func, insert, select, text, update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError, ProgrammingError

from kernel.db import get_engine
from modules.proc_watch.contract import (
    SCHEMA,
    SUMMARY_MAX_CHARS,
    Actor,
    ChangeField,
    Decision,
    ItemChange,
    ItemNotFound,
    ItemSummary,
    ItemStatus,
    PortalEntry,
    RunReport,
    StoreRefused,
    WatchItem,
)

metadata = MetaData(schema=SCHEMA)

runs = Table(
    "runs", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True)),
    Column("status", Text, nullable=False),
    Column("pages_planned", Integer, nullable=False),
    Column("pages_read", Integer, nullable=False),
    Column("rows_seen", Integer, nullable=False),
    Column("items_new", Integer, nullable=False),
    Column("items_known", Integer, nullable=False),
    Column("items_failed", Integer, nullable=False),
    Column("changes_noted", Integer, nullable=False),
    Column("summaries_kept", Integer, nullable=False, server_default="0"),
    Column("summaries_refused", Integer, nullable=False, server_default="0"),
    Column("summaries_unavailable", Integer, nullable=False, server_default="0"),
    Column("summaries_skipped", Integer, nullable=False, server_default="0"),
    Column("failures", JSONB, nullable=False),
    CheckConstraint("status IN ('running', 'ok', 'partial', 'failed', 'disabled', 'busy')", name="ck_runs_status"),
    CheckConstraint("summaries_kept >= 0", name="ck_runs_summaries_kept"),
    CheckConstraint("summaries_refused >= 0", name="ck_runs_summaries_refused"),
    CheckConstraint("summaries_unavailable >= 0", name="ck_runs_summaries_unavailable"),
    CheckConstraint("summaries_skipped >= 0", name="ck_runs_summaries_skipped"),
)

items = Table(
    "items", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("link", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("reference", Text),
    Column("published_on_text", Text),
    Column("published_on", Date),
    Column("excerpt", Text),
    Column("first_seen_at", DateTime(timezone=True), nullable=False),
    Column("run_id", BigInteger, nullable=False),
    Column("status", Text, nullable=False),
    Column("decided_by_id", Text),
    Column("decided_by_name", Text),
    Column("decided_at", DateTime(timezone=True)),
    Column("decision_note", Text),
    UniqueConstraint("link", name="uq_items_link"),
    CheckConstraint("status IN ('pending', 'accepted', 'rejected')", name="ck_items_status"),
    CheckConstraint("(status = 'pending') = (decided_at IS NULL AND decided_by_id IS NULL)", name="ck_items_decision"),
    Index("ix_items_status_id", "status", "id"),
    Index("ix_items_run_id", "run_id"),
)

item_changes = Table(
    "item_changes", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("item_id", BigInteger, ForeignKey(f"{SCHEMA}.items.id"), nullable=False),
    Column("run_id", BigInteger, nullable=False),
    Column("seen_at", DateTime(timezone=True), nullable=False),
    Column("field", Text, nullable=False),
    Column("value", Text),
    CheckConstraint("field IN ('reference', 'published_on_text', 'title')", name="ck_item_changes_field"),
    Index("ix_item_changes_item_id", "item_id", "id"),
)

summaries = Table(
    "summaries", metadata,
    Column("item_id", BigInteger, ForeignKey(f"{SCHEMA}.items.id"), primary_key=True),
    Column("text", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(f"char_length(text) BETWEEN 1 AND {SUMMARY_MAX_CHARS}", name="ck_summaries_text"),
)

_RUN_COUNTS = ("pages_planned", "pages_read", "rows_seen", "items_new", "items_known", "items_failed",
               "changes_noted", "summaries_kept", "summaries_refused", "summaries_unavailable",
               "summaries_skipped")


@contextmanager
def _guard() -> Iterator[None]:
    """Name the two database refusals the callers care about: an unmigrated schema and a trigger refusal."""
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade") from None
        if isinstance(exc.orig, psycopg.errors.InsufficientPrivilege):
            raise StoreRefused() from None
        raise


def _to_run(row) -> RunReport:
    return RunReport(run_id=row.id, status=row.status, started_at=row.started_at, finished_at=row.finished_at,
                     failures=row.failures, **{k: getattr(row, k) for k in _RUN_COUNTS})


def _to_item(row, changes: list[ItemChange], summary: ItemSummary | None = None) -> WatchItem:
    return WatchItem(
        id=row.id, link=row.link, title=row.title, reference=row.reference,
        published_on_text=row.published_on_text, published_on=row.published_on, excerpt=row.excerpt,
        first_seen_at=row.first_seen_at, run_id=row.run_id, status=row.status, changes=changes,
        decided_by_id=row.decided_by_id, decided_by=row.decided_by_name, decided_at=row.decided_at,
        decision_note=row.decision_note, summary=summary)


def _items_with_changes(conn, rows) -> list[WatchItem]:
    by_item: dict[int, list[ItemChange]] = {r.id: [] for r in rows}
    if by_item:
        for c in conn.execute(select(item_changes).where(item_changes.c.item_id.in_(list(by_item)))
                              .order_by(item_changes.c.id)):
            by_item[c.item_id].append(ItemChange(field=c.field, value=c.value, seen_at=c.seen_at, run_id=c.run_id))
    summary_by_item: dict[int, ItemSummary] = {}
    if by_item:
        for sm in conn.execute(select(summaries).where(summaries.c.item_id.in_(list(by_item)))):
            summary_by_item[sm.item_id] = ItemSummary(text=sm.text, created_at=sm.created_at)
    return [_to_item(r, by_item[r.id], summary_by_item.get(r.id)) for r in rows]


class SqlWatchStore:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    @contextmanager
    def run_lock(self) -> Iterator[bool]:
        """Session advisory lock on a connection held for the block, released in `finally`."""
        with _guard(), self.engine.connect() as conn:
            got = bool(conn.execute(text("SELECT pg_try_advisory_lock(hashtextextended('proc_watch:run', 0))"))
                       .scalar_one())
            conn.commit()
            try:
                yield got
            finally:
                if got:
                    conn.rollback()
                    conn.execute(text("SELECT pg_advisory_unlock(hashtextextended('proc_watch:run', 0))"))
                    conn.commit()

    def start_run(self, at: datetime) -> int:
        values = {"started_at": at, "status": "running", "failures": {}, **{k: 0 for k in _RUN_COUNTS}}
        with _guard(), self.engine.begin() as conn:
            return conn.execute(insert(runs).values(**values).returning(runs.c.id)).scalar_one()

    def finish_run(self, run_id: int, report: RunReport) -> None:
        values = {"status": report.status, "finished_at": report.finished_at, "failures": report.failures,
                  **{k: getattr(report, k) for k in _RUN_COUNTS}}
        with _guard(), self.engine.begin() as conn:
            done = conn.execute(update(runs).where(and_(runs.c.id == run_id, runs.c.status == "running"))
                                .values(**values).returning(runs.c.id)).first()
        if done is None:
            raise StoreRefused()

    def last_run(self) -> RunReport | None:
        with _guard(), self.engine.connect() as conn:
            row = conn.execute(select(runs).order_by(runs.c.id.desc()).limit(1)).first()
        return None if row is None else _to_run(row)

    def last_finished_run(self) -> RunReport | None:
        with _guard(), self.engine.connect() as conn:
            row = conn.execute(select(runs).where(runs.c.status != "running")
                               .order_by(runs.c.id.desc()).limit(1)).first()
        return None if row is None else _to_run(row)

    def insert_item(self, entry: PortalEntry, run_id: int, at: datetime) -> tuple[WatchItem, bool]:
        values = {**entry.model_dump(), "first_seen_at": at, "run_id": run_id, "status": "pending"}
        with _guard(), self.engine.begin() as conn:
            row = conn.execute(pg_insert(items).values(**values).on_conflict_do_nothing(index_elements=["link"])
                               .returning(*items.c)).first()
            created = row is not None
            if row is None:  # already known (also when a concurrent insert of the same link just committed)
                row = conn.execute(select(items).where(items.c.link == entry.link)).one()
            return _items_with_changes(conn, [row])[0], created

    def note_change(self, item_id: int, field: ChangeField, value: str | None, run_id: int, at: datetime) -> None:
        try:
            with _guard(), self.engine.begin() as conn:
                conn.execute(insert(item_changes).values(item_id=item_id, run_id=run_id, seen_at=at, field=field,
                                                         value=value))
        except IntegrityError as exc:
            if isinstance(exc.orig, psycopg.errors.ForeignKeyViolation):
                raise ItemNotFound() from None
            raise

    def latest_value(self, item_id: int, field: ChangeField) -> str | None:
        with _guard(), self.engine.connect() as conn:
            row = conn.execute(select(items).where(items.c.id == item_id)).first()
            if row is None:
                raise ItemNotFound()
            last = conn.execute(select(item_changes.c.value).where(and_(item_changes.c.item_id == item_id,
                                                                        item_changes.c.field == field))
                                .order_by(item_changes.c.id.desc()).limit(1)).first()
        return last.value if last is not None else getattr(row, field)

    def items_first_seen_in(self, run_id: int) -> list[WatchItem]:
        with _guard(), self.engine.connect() as conn:
            rows = conn.execute(select(items).where(items.c.run_id == run_id).order_by(items.c.id)).all()
            return _items_with_changes(conn, rows)

    def list_items(self, status: ItemStatus | None, limit: int) -> list[WatchItem]:
        stmt = select(items)
        if status is not None:
            stmt = stmt.where(items.c.status == status)
        with _guard(), self.engine.connect() as conn:
            rows = conn.execute(stmt.order_by(items.c.id.desc()).limit(limit)).all()
            return _items_with_changes(conn, rows)

    def get_item(self, item_id: int) -> WatchItem | None:
        with _guard(), self.engine.connect() as conn:
            row = conn.execute(select(items).where(items.c.id == item_id)).first()
            return None if row is None else _items_with_changes(conn, [row])[0]

    def insert_summary(self, item_id: int, text: str, at: datetime) -> bool:
        try:
            with _guard(), self.engine.begin() as conn:
                done = conn.execute(pg_insert(summaries).values(item_id=item_id, text=text, created_at=at)
                                    .on_conflict_do_nothing(index_elements=["item_id"])
                                    .returning(summaries.c.item_id)).first()
        except IntegrityError as exc:  # an unknown item (foreign key) or a text outside 1 to 600 characters
            if isinstance(exc.orig, (psycopg.errors.ForeignKeyViolation, psycopg.errors.CheckViolation)):
                raise StoreRefused() from None
            raise
        return done is not None

    def count_pending(self) -> int:
        with _guard(), self.engine.connect() as conn:
            return int(conn.execute(select(func.count()).select_from(items)
                                    .where(items.c.status == "pending")).scalar_one())

    def decide(self, item_id: int, decision: Decision, actor: Actor, note: str | None,
               at: datetime) -> WatchItem | None:
        with _guard(), self.engine.begin() as conn:
            row = conn.execute(
                update(items).where(and_(items.c.id == item_id, items.c.status == "pending"))
                .values(status=decision, decided_by_id=actor.id, decided_by_name=actor.name, decided_at=at,
                        decision_note=note).returning(*items.c)).first()
            return None if row is None else _items_with_changes(conn, [row])[0]
