from datetime import datetime

from modules.proc_contracts.contract import PlanItem, TenderLot, get_tender, list_plan, list_tenders


def test_lot_ids_and_counts():
    lots = list_tenders()
    # 18 tenders, of which 104 has 3 lots and 111 has 2: 15 + 3 + 3 = 21 lots
    assert len(lots) == 21
    assert len({t.id for t in lots}) == 21
    assert [t.id for t in get_tender(104)] == ["104.1", "104.2", "104.3"]
    assert get_tender(106)[0].id == "106" and get_tender(106)[0].lot_index is None


def test_dates_parsed():
    t106 = get_tender(106)[0]
    # opening = 2026-11-27 minus 116 days = 2026-08-03 at 10:00; J120 = opening + 121 days = 2026-12-02
    assert t106.opening == datetime(2026, 8, 3, 10, 0)
    assert t106.j120 == datetime(2026, 12, 2, 10, 0)
    assert t106.status == "approved_waiting_signature"


def test_status_filter_and_plan():
    # under evaluation: 104.1, 104.2, 108, 111.1
    assert len(list_tenders(status="under_evaluation")) == 4
    plan = list_plan()
    # plan workbook: 8 tender rows and 3 consultation rows
    assert sum(p.kind == "tender" for p in plan) == 8
    assert sum(p.kind == "consultation" for p in plan) == 3


def test_single_row_tender_has_no_lot_index():
    lots = TenderLot.from_clean_rows([{"n": 1, "status": "published"}, {"n": 2, "status": "published"},
                                      {"n": 2, "status": "published"}])
    assert [t.id for t in lots] == ["1", "2.1", "2.2"]
    assert PlanItem.from_clean({"tenders": [{"n": 3, "kind": "tender", "object": "x"}]})[0].id == "tender-3"
