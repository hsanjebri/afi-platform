"""PostgreSQL storage for proc_execution (schema proc_execution): delivery dates recorded by people."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import BigInteger, Column, Date, DateTime, Engine, Identity, Index, MetaData, Table, Text, func, insert, select
from sqlalchemy.exc import ProgrammingError

from kernel.db import get_engine
from modules.proc_execution.contract import SCHEMA, Delivery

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
