"""PostgreSQL decision log of internal rules (SQLAlchemy Core), append-only.

The migration proc_rules_0003 holds a frozen copy of these definitions. Triggers refuse UPDATE, DELETE and TRUNCATE.
`effective_at` is the database clock read by the INSERT itself, under a per-rule advisory lock that is held until
the commit: decisions of one rule are therefore stamped in commit order, never with the caller's clock.
No SQL parameter is logged.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import (
    BigInteger, CheckConstraint, Column, DateTime, Engine, Identity, Index, MetaData, Table, Text, func, select, text,
)
from sqlalchemy.exc import ProgrammingError

from kernel.db import get_engine
from modules.proc_rules.decisions import RuleDecision

SCHEMA = "proc_rules"

metadata = MetaData(schema=SCHEMA)

rule_decisions = Table(
    "rule_decisions", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("rule_id", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("kind_pinned", Text, nullable=False),
    Column("fingerprint", Text, nullable=False),
    Column("decided_by", Text, nullable=False),
    Column("role", Text, nullable=False),
    Column("note_ref", Text),
    Column("reason", Text, nullable=False),
    Column("undoes", BigInteger),
    Column("effective_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("action IN ('validate', 'deactivate', 'undo')", name="ck_rule_decisions_action"),
    Index("ix_rule_decisions_rule_id", "rule_id"),
)

_FIELDS = ("rule_id", "action", "kind_pinned", "fingerprint", "decided_by", "role", "note_ref", "reason", "undoes")


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade") from None
        raise


def _to_row(row) -> RuleDecision:
    return RuleDecision(decision_id=row.id, effective_at=row.effective_at, **{k: getattr(row, k) for k in _FIELDS})


class SqlDecisionStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine

    @property
    def engine(self) -> Engine:
        return self._engine if self._engine is not None else get_engine()

    def append(self, decision: RuleDecision) -> RuleDecision:
        values = {k: getattr(decision, k) for k in _FIELDS}
        t = rule_decisions
        with _migrated(), self.engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 62))"),
                         {"key": f"rule_decision:{decision.rule_id}"})
            # the stamp is taken by the last statement of the transaction, after the lock is held; never earlier
            # than the previous decision of the rule, whatever the clock does
            previous = select(func.max(t.c.effective_at)).where(t.c.rule_id == decision.rule_id).scalar_subquery()
            stamp = func.greatest(func.clock_timestamp(), func.coalesce(previous + text("interval '1 microsecond'"),
                                                                        func.clock_timestamp()))
            row = conn.execute(t.insert().values(**values, effective_at=stamp).returning(t)).one()
        return _to_row(row)

    def list(self, rule_id: str | None = None) -> list[RuleDecision]:
        stmt = select(rule_decisions)
        if rule_id is not None:
            stmt = stmt.where(rule_decisions.c.rule_id == rule_id)
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(stmt.order_by(rule_decisions.c.id)).all()
        return [_to_row(r) for r in rows]
