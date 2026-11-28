"""PostgreSQL store of rule confirmations (SQLAlchemy Core), append-only.

The migration proc_rules_0002 holds a frozen copy of these definitions. Triggers refuse UPDATE, DELETE and TRUNCATE.
No SQL parameter is logged.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import BigInteger, Column, DateTime, Engine, Identity, Index, MetaData, Table, Text, \
    UniqueConstraint, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import ProgrammingError

from kernel.db import get_engine
from modules.proc_rules.confirmations import RuleConfirmation

SCHEMA = "proc_rules"

metadata = MetaData(schema=SCHEMA)

rule_confirmations = Table(
    "rule_confirmations", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("rule_id", Text, nullable=False),
    Column("fingerprint", Text, nullable=False),
    Column("text_id", Text, nullable=False),
    Column("article", Text, nullable=False),
    Column("version", Text, nullable=False),
    Column("confirmed_by", Text, nullable=False),
    Column("confirmed_at", DateTime(timezone=True), nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint("rule_id", "fingerprint", "text_id", "article", "version", "confirmed_by",
                     name="uq_rule_confirmations_key"),
    Index("ix_rule_confirmations_rule_id", "rule_id"),
)

_KEY = ("rule_id", "fingerprint", "text_id", "article", "version", "confirmed_by")
_FIELDS = (*_KEY, "confirmed_at")


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade") from None
        raise


def _to_row(row) -> RuleConfirmation:
    return RuleConfirmation(id=row.id, **{k: getattr(row, k) for k in _FIELDS})


class SqlConfirmationStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine

    @property
    def engine(self) -> Engine:
        return self._engine if self._engine is not None else get_engine()

    def add(self, confirmation: RuleConfirmation) -> RuleConfirmation:
        values = {k: getattr(confirmation, k) for k in _FIELDS}
        t = rule_confirmations
        with _migrated(), self.engine.begin() as conn:
            conn.execute(insert(t).values(**values).on_conflict_do_nothing(constraint="uq_rule_confirmations_key"))
            row = conn.execute(select(t).where(*(t.c[k] == values[k] for k in _KEY))).one()
        return _to_row(row)

    def list(self, rule_id: str | None = None) -> list[RuleConfirmation]:
        stmt = select(rule_confirmations)
        if rule_id is not None:
            stmt = stmt.where(rule_confirmations.c.rule_id == rule_id)
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(stmt.order_by(rule_confirmations.c.id)).all()
        return [_to_row(r) for r in rows]
