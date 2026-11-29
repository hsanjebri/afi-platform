"""The seven post-award phases on PostgreSQL (#68): migration 0003 against the adapter tables, and a round trip."""
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_execution import service
from modules.proc_execution.adapters import sql
from modules.proc_execution.adapters.sql import SqlPhaseStore
from modules.proc_execution.contract import POST_AWARD_PHASES, SCHEMA, PhaseRejected, phase_tables
from modules.proc_execution.tests.phase_helpers import AS_OF, NOW, REF, known_lots, trail  # noqa: F401
from modules.proc_execution.tests.test_phases_post_award import LIFE

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.mark.parametrize("phase", POST_AWARD_PHASES)
def test_phase_tables_match_migration(engine, phase):
    insp = inspect(engine)
    table = sql._PHASE_TABLES[phase]
    reflected = {c["name"]: c for c in insp.get_columns(table.name, schema=SCHEMA)}
    declared = {c.name: c for c in table.columns}
    assert reflected.keys() == declared.keys()
    for name, col in declared.items():
        assert str(reflected[name]["type"].compile(dialect=postgresql.dialect())) == \
            str(col.type.compile(dialect=postgresql.dialect())), name
        assert reflected[name]["nullable"] == col.nullable, name
    assert insp.get_pk_constraint(table.name, schema=SCHEMA)["constrained_columns"] == ["id"]
    indexes = {(tuple(i["column_names"]), bool(i["unique"])) for i in insp.get_indexes(table.name, schema=SCHEMA)}
    assert indexes == {(tuple(c.name for c in i.columns), bool(i.unique)) for i in table.indexes}
    assert phase_tables()[phase] == f"{SCHEMA}.{POST_AWARD_PHASES[phase]}"


def test_no_other_table_and_amounts_are_to_the_millime(engine):
    assert set(inspect(engine).get_table_names(schema=SCHEMA)) == {
        "alembic_version", "deliveries", *POST_AWARD_PHASES.values()}
    for table in sql._PHASE_TABLES.values():
        for col in table.columns:
            if "amount" in col.name or "balance" in col.name or "penalties" in col.name:
                assert str(col.type.compile(dialect=postgresql.dialect())) == "NUMERIC(14, 3)", col.name


def test_every_phase_round_trips_in_postgres(engine):
    ps = SqlPhaseStore(engine)
    saved = [service.record_phase(r, user_id="u1", user_name="Service technique", confirmed=True, as_of=AS_OF,
                                  now=NOW, store=ps) for r in LIFE]
    assert {s.phase for s in saved} == set(POST_AWARD_PHASES)
    for phase in POST_AWARD_PHASES:
        got = service.phase_history(phase, "NEW-1", store=ps)
        assert got == [s for s in saved if s.phase == phase]
    contract = service.phase_history("contract", "NEW-1", store=ps)[0]
    assert contract.amount_excl_vat == Decimal("500000.500") and contract.lot_id == "11"
    assert contract.recorded_at == NOW and contract.recorded_by_name == "Service technique"
    acceptance = service.phase_history("acceptances", "NEW-1", store=ps)[0]
    assert (acceptance.on, acceptance.with_reserves) == (date(2026, 11, 17), True)
    assert ps.ping() == {"phases": {"contract": 1, "service_orders": 1, "payment_statements": 1, "amendments": 1,
                                    "acceptances": 2, "guarantees": 1, "final_settlement": 1}}


def test_unique_indexes_stand_behind_the_checks(engine):
    ps = SqlPhaseStore(engine)
    for r in LIFE:
        service.record_phase(r, user_id="u1", user_name="x", confirmed=True, as_of=AS_OF, now=NOW, store=ps)
    # a second writer that passed the service checks at the same moment is stopped by the database
    for phase in ("contract", "final_settlement"):
        row = service.phase_history(phase, "NEW-1", store=ps)[0]
        with pytest.raises(PhaseRejected, match="déjà enregistrée"):
            ps.add(row.model_copy(update={"id": None}))
