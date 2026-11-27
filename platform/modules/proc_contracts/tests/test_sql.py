import pytest

from kernel.db import db_available
from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.adapters.sql import SqlRepository


@pytest.mark.afi_data
@pytest.mark.integration
def test_sql_round_trip_matches_json():
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    js = JsonRepository()
    lots, items = js.list_lots(), js.list_plan()
    sql = SqlRepository()
    assert sql.replace_all(lots, items) == {"tender_lots": 51, "plan_items": 31}
    assert sql.list_lots() == lots
    assert sql.replace_all(lots, items) == {"tender_lots": 51, "plan_items": 31}  # idempotent
    assert sql.list_plan() == sorted(items, key=lambda p: p.id)


@pytest.mark.afi_data
@pytest.mark.integration
def test_sql_record_event_round_trip():
    from datetime import date

    from sqlalchemy import delete

    from modules.proc_contracts.adapters.sql import lifecycle_events
    from modules.proc_contracts.contract import LifecycleEvent
    from modules.proc_contracts.service import record_event

    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    js, sql = JsonRepository(), SqlRepository()
    sql.replace_all(js.list_lots(), js.list_plan())
    try:
        rec = record_event(LifecycleEvent(lot_id="12", step="evaluation_report", on=date(2026, 11, 27),
                                          recorded_by="pytest", confirmed=True),
                           as_of=date(2026, 11, 27), repo=sql)
        assert rec.id is not None and rec.status_after == "evaluated"
        assert next(t for t in sql.list_lots() if t.id == "12").status == "evaluated"
        assert sql.list_events("12")[-1] == rec
    finally:  # restore AFI's data and drop the test trace
        sql.replace_all(js.list_lots(), js.list_plan())
        with sql.engine.begin() as conn:
            conn.execute(delete(lifecycle_events).where(lifecycle_events.c.recorded_by == "pytest"))
