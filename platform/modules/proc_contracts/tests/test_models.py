import pytest
from datetime import datetime

from modules.proc_contracts.contract import PlanItem, TenderLot, get_tender, list_plan, list_tenders


@pytest.mark.afi_data
def test_lot_ids_and_counts():
    lots = list_tenders()
    assert len(lots) == 51
    assert len({t.id for t in lots}) == 51
    assert [t.id for t in get_tender(11)] == ["11.1", "11.2", "11.3"]
    assert get_tender(10)[0].id == "10" and get_tender(10)[0].lot_index is None


@pytest.mark.afi_data
def test_dates_parsed():
    t10 = get_tender(10)[0]
    assert t10.opening == datetime(2026, 8, 4, 9, 30)
    assert t10.j120 == datetime(2026, 12, 3, 9, 30)
    assert t10.status == "approved_waiting_signature"


@pytest.mark.afi_data
def test_status_filter_and_plan():
    assert len(list_tenders(status="under_evaluation")) == 4
    plan = list_plan()
    assert sum(p.kind == "tender" for p in plan) == 26
    assert sum(p.kind == "consultation" for p in plan) == 5


def test_single_row_tender_has_no_lot_index():
    lots = TenderLot.from_clean_rows([{"n": 1, "status": "published"}, {"n": 2, "status": "published"},
                                      {"n": 2, "status": "published"}])
    assert [t.id for t in lots] == ["1", "2.1", "2.2"]
    assert PlanItem.from_clean({"tenders": [{"n": 3, "kind": "tender", "object": "x"}]})[0].id == "tender-3"
