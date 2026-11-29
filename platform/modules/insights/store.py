"""PostgreSQL storage for insights (schema insights): captured events and the daily summary."""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date, datetime

import psycopg
from sqlalchemy import (
    CHAR, CheckConstraint, Column, Connection, Date, DateTime, Engine, Index, Integer, MetaData,
    PrimaryKeyConstraint, Table, Text, select, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError

from kernel.db import get_engine
from modules.insights.contract import SCHEMA, SUMMARY_TZ, BreakdownRow, CapturedEvent, InsightsUnavailable, SummaryRebuild
from modules.insights.projection import RESIDUAL_VALUE

metadata = MetaData(schema=SCHEMA)

events = Table(
    "events", metadata,
    Column("event_id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("module", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("target_id", Text),
    Column("session_ref", CHAR(64)),
    Column("session_key_fp", CHAR(8)),
    Column("actor_kind", Text, nullable=False),
    Column("attrs", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("captured_at", DateTime(timezone=True), nullable=False, server_default=text("now()")),
    CheckConstraint("char_length(event_id) BETWEEN 1 AND 64", name="ck_insights_events_event_id"),
    CheckConstraint("(session_ref IS NULL) = (session_key_fp IS NULL)", name="ck_insights_events_session_pair"),
    Index("ix_insights_events_name_at", "name", "at"),
)

daily_summary = Table(
    "daily_summary", metadata,
    Column("day", Date, nullable=False),
    Column("event_name", Text, nullable=False),
    Column("dimension", Text, nullable=False),
    Column("value", Text, nullable=False),
    Column("n_events", Integer, nullable=False),
    Column("n_sessions", Integer, nullable=False),
    PrimaryKeyConstraint("day", "event_name", "dimension", "value", name="pk_insights_daily_summary"),
)

_LOCK = "SELECT pg_advisory_xact_lock(hashtext('insights_daily_summary'))"
_LO = f"CAST(:day_from AS date)::timestamp AT TIME ZONE '{SUMMARY_TZ}'"
_HI = f"(CAST(:day_to AS date) + 1)::timestamp AT TIME ZONE '{SUMMARY_TZ}'"


@contextmanager
def _unavailable(operation: str) -> Iterator[None]:
    try:
        yield
    except (SQLAlchemyError, psycopg.Error, OSError) as exc:
        raise InsightsUnavailable(f"insights store unavailable during {operation} ({type(exc).__name__})") from None


class SqlCaptureStore:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    def insert_event(self, captured: CapturedEvent) -> bool:
        stmt = (pg_insert(events).values(
            event_id=captured.event_id, name=captured.name, module=captured.module, at=captured.at,
            target_id=captured.target_id, session_ref=captured.session_ref,
            session_key_fp=captured.session_key_fp, actor_kind=captured.actor_kind, attrs=captured.attrs)
            .on_conflict_do_nothing(index_elements=["event_id"])
            .returning(events.c.event_id))
        with _unavailable("capture"), self.engine.begin() as conn:
            return conn.execute(stmt).first() is not None


def tunis_date(engine: Engine, now: datetime) -> date:
    """The Africa/Tunis calendar date of an aware instant, computed by the database."""
    with _unavailable("tunis_date"), engine.connect() as conn:
        return conn.execute(
            text(f"SELECT (CAST(:now AS timestamptz) AT TIME ZONE '{SUMMARY_TZ}')::date"), {"now": now}).scalar_one()


def _insert_groups(conn: Connection, day_from: date, day_to: date,
                   dimensions: Mapping[str, Sequence[str]]) -> int:
    """Insert the groups of the window; n_sessions is the largest distinct-reference count under one key."""
    params: dict[str, object] = {"day_from": day_from, "day_to": day_to}
    parts = [f"SELECT day, name, 'all' AS dimension, '' AS value, session_ref, session_key_fp FROM ev"]
    for i, (name, dims) in enumerate(dimensions.items()):
        params[f"n{i}"] = name
        for j, dim in enumerate(dims):
            params[f"d{i}_{j}"] = dim
            parts.append(
                f"SELECT day, name, CAST(:d{i}_{j} AS text), attrs ->> :d{i}_{j}, session_ref, session_key_fp "
                f"FROM ev WHERE name = :n{i} AND attrs ->> :d{i}_{j} IS NOT NULL")
            parts.append(    # the residual cell: sessions with no value for this dimension (coverage, never shown)
                f"SELECT day, name, CAST(:d{i}_{j} AS text), '{RESIDUAL_VALUE}', session_ref, session_key_fp "
                f"FROM ev WHERE name = :n{i} AND attrs ->> :d{i}_{j} IS NULL")
    sql = f"""
        WITH ev AS (
            SELECT name, (at AT TIME ZONE '{SUMMARY_TZ}')::date AS day, session_ref, session_key_fp, attrs
            FROM {SCHEMA}.events WHERE at >= {_LO} AND at < {_HI}
        ), grp AS (
            {" UNION ALL ".join(parts)}
        ), per_key AS (
            SELECT day, name, dimension, value, session_key_fp,
                   count(*) AS n_events, count(DISTINCT session_ref) AS n_sessions
            FROM grp GROUP BY day, name, dimension, value, session_key_fp
        )
        INSERT INTO {SCHEMA}.daily_summary (day, event_name, dimension, value, n_events, n_sessions)
        SELECT day, name, dimension, value, CAST(sum(n_events) AS integer), CAST(max(n_sessions) AS integer)
        FROM per_key GROUP BY day, name, dimension, value
    """
    return conn.execute(text(sql), params).rowcount


def rebuild(engine: Engine, day_from: date, day_to: date,
            dimensions: Mapping[str, Sequence[str]]) -> SummaryRebuild:
    """Replace the summary rows of a window of Tunis days, all or nothing."""
    window = {"day_from": day_from, "day_to": day_to}
    with _unavailable("rebuild"), engine.begin() as conn:
        conn.execute(text(_LOCK))
        conn.execute(text(f"DELETE FROM {SCHEMA}.daily_summary WHERE day BETWEEN :day_from AND :day_to"), window)
        groups = _insert_groups(conn, day_from, day_to, dimensions)
        n_events = conn.execute(
            text(f"SELECT count(*) FROM {SCHEMA}.events WHERE at >= {_LO} AND at < {_HI}"), window).scalar_one()
    return SummaryRebuild(day_from=day_from, day_to=day_to, events=n_events, groups=groups)


def read_summary(engine: Engine, day_from: date, day_to: date, event_name: str | None) -> list[BreakdownRow]:
    stmt = (select(daily_summary).where(daily_summary.c.day.between(day_from, day_to))
            .order_by(daily_summary.c.day, daily_summary.c.event_name, daily_summary.c.dimension,
                      daily_summary.c.value))
    if event_name is not None:
        stmt = stmt.where(daily_summary.c.event_name == event_name)
    with _unavailable("read_summary"), engine.connect() as conn:
        return [BreakdownRow(day=r.day, event_name=r.event_name, dimension=r.dimension, value=r.value,
                             n_events=r.n_events, n_sessions=r.n_sessions) for r in conn.execute(stmt)]
