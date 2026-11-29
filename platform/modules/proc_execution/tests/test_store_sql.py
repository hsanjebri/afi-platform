"""proc_execution on PostgreSQL: migration vs adapter table (drift guard) and the latest recorded delivery."""
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_execution import service
from modules.proc_execution.adapters import sql
from modules.proc_execution.adapters.sql import SqlDeliveryStore
from modules.proc_execution.contract import POST_AWARD_PHASES, SCHEMA

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

NOW = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
AS_OF = date(2026, 11, 27)


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture(autouse=True)
def no_trail(monkeypatch):
    from modules.audit import contract as audit
    monkeypatch.setattr(audit, "record", lambda event: event)


def test_migration_matches_adapter_table(engine):
    insp = inspect(engine)
    table = sql.deliveries
    reflected = {c["name"]: c for c in insp.get_columns(table.name, schema=SCHEMA)}
    declared = {c.name: c for c in table.columns}
    assert reflected.keys() == declared.keys()
    for name, col in declared.items():
        assert str(reflected[name]["type"].compile(dialect=postgresql.dialect())) == \
            str(col.type.compile(dialect=postgresql.dialect())), name
        assert reflected[name]["nullable"] == col.nullable, name
    assert insp.get_pk_constraint(table.name, schema=SCHEMA)["constrained_columns"] == ["id"]
    assert {tuple(i["column_names"]) for i in insp.get_indexes(table.name, schema=SCHEMA)} == {("contract_ref", "id")}
    assert set(insp.get_table_names(schema=SCHEMA)) == {
        "alembic_version", "deliveries", *POST_AWARD_PHASES.values()}


def test_latest_recording_counts(engine):
    s = SqlDeliveryStore(engine)
    for day in (date(2026, 11, 10), date(2026, 11, 12)):
        service.record_delivery("S-04", day, user_id="u1", user_name="Service technique", confirmed=True,
                                note="PV", as_of=AS_OF, now=NOW, store=s)
    service.record_delivery("S-06", date(2026, 11, 21), user_id="u2", user_name="Achats", confirmed=True,
                            as_of=AS_OF, now=NOW, store=s)
    latest = s.latest()
    assert {k: v.delivered for k, v in latest.items()} == {"S-04": date(2026, 11, 12), "S-06": date(2026, 11, 21)}
    assert [d.note for d in s.history("S-04")] == ["PV", "PV"]
    assert service.penalty_line("S-06", AS_OF, store=s).days_late == 0   # 1 day late, 5 suspension days
    assert s.ping() == {"store": "db", "deliveries": 3}
