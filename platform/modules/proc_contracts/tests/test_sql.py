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
