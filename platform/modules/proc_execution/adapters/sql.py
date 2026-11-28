"""PostgreSQL storage for proc_execution (schema proc_execution): delivery dates recorded by people."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from pydantic import TypeAdapter
from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, Engine, Identity, Index, Integer, MetaData, Numeric, Table, Text, func,
    insert, select,
)
from sqlalchemy.exc import IntegrityError, ProgrammingError

from kernel.db import get_engine
from modules.proc_execution.contract import SCHEMA, Delivery, PhaseRecord, PhaseRejected

metadata = MetaData(schema=SCHEMA)

deliveries = Table(
    "deliveries", metadata,
    Column("id", BigInteger, Identity(always=True), primary_key=True),
    Column("contract_ref", Text, nullable=False),
    Column("delivered", Date, nullable=False),
    Column("recorded_by", Text, nullable=False),
    Column("recorded_by_name", Text, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("note", Text),
    Index("ix_deliveries_contract_ref_id", "contract_ref", "id"),
)


# The seven phases after the award (#68), append-only, one table each (proc_execution_0003). Amounts are TND to the millime.
def _money(name: str, nullable: bool = False) -> Column:
    return Column(name, Numeric(14, 3), nullable=nullable)


def _phase_table(name: str, *columns: Column, unique_ref: bool = False) -> Table:
    index = Index(f"ux_{name}_contract_ref", "contract_ref", unique=True) if unique_ref else \
        Index(f"ix_{name}_contract_ref_id", "contract_ref", "id")
    return Table(
        name, metadata,
        Column("id", BigInteger, Identity(always=True), primary_key=True),
        Column("contract_ref", Text, nullable=False),
        *columns,
        Column("recorded_by", Text, nullable=False),
        Column("recorded_by_name", Text, nullable=False),
        Column("recorded_at", DateTime(timezone=True), nullable=False),
        Column("note", Text),
        index,
    )


signed_contracts = _phase_table(
    "signed_contracts", Column("lot_id", Text), Column("signed_on", Date, nullable=False),
    _money("amount_excl_vat"), Column("duration_days", Integer, nullable=False),
    Column("daily_rate", Text, nullable=False), unique_ref=True)
service_orders = _phase_table(
    "service_orders", Column("kind", Text, nullable=False), Column("issued_on", Date, nullable=False))
payment_statements = _phase_table(
    "payment_statements", Column("kind", Text, nullable=False), _money("amount_excl_vat"),
    Column("submitted_on", Date, nullable=False), Column("paid_on", Date))
amendments = _phase_table(
    "amendments", Column("signed_on", Date, nullable=False), _money("amount_delta"),
    Column("days_delta", Integer, nullable=False))
acceptances = _phase_table(
    "acceptances", Column("kind", Text, nullable=False), Column("on_date", Date, nullable=False),
    Column("with_reserves", Boolean, nullable=False))
guarantees = _phase_table(
    "guarantees", Column("kind", Text, nullable=False), _money("amount"), Column("issued_on", Date, nullable=False),
    Column("released_on", Date))
final_settlements = _phase_table(
    "final_settlements", Column("settled_on", Date, nullable=False), _money("balance_excl_vat"),
    _money("penalties_withheld"), unique_ref=True)

_PHASE_TABLES: dict[str, Table] = {
    "contract": signed_contracts, "service_orders": service_orders, "payment_statements": payment_statements,
    "amendments": amendments, "acceptances": acceptances, "guarantees": guarantees,
    "final_settlement": final_settlements,
}
_RENAMED = {"acceptances": ("on", "on_date")}     # `on` reads badly in SQL
_PHASE_RECORD = TypeAdapter(PhaseRecord)


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade") from None
        raise


def _to_delivery(row) -> Delivery:
    return Delivery(id=row.id, contract_ref=row.contract_ref, delivered=row.delivered, recorded_by=row.recorded_by,
                    recorded_by_name=row.recorded_by_name, recorded_at=row.recorded_at, note=row.note)


class SqlDeliveryStore:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    def add(self, delivery: Delivery) -> Delivery:
        values = delivery.model_dump(exclude={"id"})
        with _migrated(), self.engine.begin() as conn:
            row = conn.execute(insert(deliveries).values(**values).returning(*deliveries.c)).one()
        return _to_delivery(row)

    def latest(self) -> dict[str, Delivery]:
        last = (select(deliveries.c.contract_ref, func.max(deliveries.c.id).label("id"))
                .group_by(deliveries.c.contract_ref).subquery())
        stmt = select(deliveries).join(last, deliveries.c.id == last.c.id)
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(stmt).all()
        return {r.contract_ref: _to_delivery(r) for r in rows}

    def history(self, ref: str) -> list[Delivery]:
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(select(deliveries).where(deliveries.c.contract_ref == ref)
                                .order_by(deliveries.c.id)).all()
        return [_to_delivery(r) for r in rows]

    def ping(self) -> dict:
        with _migrated(), self.engine.connect() as conn:
            count = conn.execute(select(func.count()).select_from(deliveries)).scalar_one()
        return {"store": "db", "deliveries": int(count)}


def _row_values(record: PhaseRecord) -> dict:
    values = record.model_dump(exclude={"id", "phase"})
    if record.phase in _RENAMED:
        old, new = _RENAMED[record.phase]
        values[new] = values.pop(old)
    return values


def _to_record(phase: str, row) -> PhaseRecord:
    values = dict(row._mapping)
    if phase in _RENAMED:
        old, new = _RENAMED[phase]
        values[old] = values.pop(new)
    return _PHASE_RECORD.validate_python({**values, "phase": phase})


class SqlPhaseStore:
    def __init__(self, engine: Engine | None = None):
        self.engine = engine or get_engine()

    def add(self, record: PhaseRecord) -> PhaseRecord:
        table = _PHASE_TABLES[record.phase]
        try:
            with _migrated(), self.engine.begin() as conn:
                row = conn.execute(insert(table).values(**_row_values(record)).returning(*table.c)).one()
        except IntegrityError as exc:       # the unique index on the contract ref (signed contract, final settlement)
            if isinstance(exc.orig, psycopg.errors.UniqueViolation):
                raise PhaseRejected("Cette phase est déjà enregistrée pour ce marché.") from None
            raise
        return _to_record(record.phase, row)

    def history(self, phase: str, contract_ref: str) -> list[PhaseRecord]:
        table = _PHASE_TABLES[phase]
        with _migrated(), self.engine.connect() as conn:
            rows = conn.execute(select(table).where(table.c.contract_ref == contract_ref).order_by(table.c.id)).all()
        return [_to_record(phase, r) for r in rows]

    def ping(self) -> dict:
        counts = {}
        with _migrated(), self.engine.connect() as conn:
            for phase, table in _PHASE_TABLES.items():
                counts[phase] = int(conn.execute(select(func.count()).select_from(table)).scalar_one())
        return {"phases": counts}
