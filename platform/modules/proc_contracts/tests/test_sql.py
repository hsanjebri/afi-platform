import pytest

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.adapters.sql import SqlRepository


@pytest.mark.integration
def test_sql_round_trip_matches_json():
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    js = JsonRepository()
    lots, items = js.list_lots(), js.list_plan()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            sql = SqlRepository(engine)
            assert sql.replace_all(lots, items) == {"tender_lots": 21, "plan_items": 11}
            assert sql.list_lots() == lots
            assert sql.replace_all(lots, items) == {"tender_lots": 21, "plan_items": 11}  # idempotent
            assert sql.list_plan() == sorted(items, key=lambda p: p.id)
        finally:
            engine.dispose()


@pytest.mark.integration
def test_sql_record_event_round_trip():
    from datetime import date

    from sqlalchemy import delete

    from modules.proc_contracts.adapters.sql import lifecycle_events
    from modules.proc_contracts.contract import LifecycleEvent
    from modules.proc_contracts.service import record_event

    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    js = JsonRepository()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            sql = SqlRepository(engine)
            sql.replace_all(js.list_lots(), js.list_plan())
            try:
                rec = record_event(LifecycleEvent(lot_id="104.1", step="evaluation_report",
                                                  on=date(2026, 11, 27), recorded_by="pytest",
                                                  confirmed=True),
                                   as_of=date(2026, 11, 27), repo=sql)
                assert rec.id is not None and rec.status_after == "evaluated"  # 104.1 is under evaluation; a report today closes it
                assert next(t for t in sql.list_lots() if t.id == "104.1").status == "evaluated"
                assert sql.list_events("104.1")[-1] == rec
            finally:  # redundant (the database is dropped), kept as the trace cleanup
                with sql.engine.begin() as conn:
                    conn.execute(delete(lifecycle_events)
                                 .where(lifecycle_events.c.recorded_by == "pytest"))
        finally:
            engine.dispose()
