"""Lots that turned critical since yesterday (#88): yesterday's risk is recomputed with the same seed."""
from datetime import date

from modules.proc_assistant import morning_briefing as mb
from modules.proc_or.contract import LotRisk


def risk(lot_id: str = "1.1", value: float | None = 0.8, flags=(), days_left: int = 10) -> LotRisk:
    n = int(lot_id.split(".")[0])
    return LotRisk(lot_id=lot_id, n=n, lot=None, status="published", j120=date(2026, 12, 10), days_left=days_left,
                   risk=value, simulated=True, current_step="opening", elapsed_days=None, flags=list(flags))


def test_0_49_to_0_50_counted():
    assert [r.lot_id for r in mb.turned_critical([risk(value=0.5)], {"1.1": risk(value=0.49)})] == ["1.1"]


def test_0_4999_to_0_5_counted():
    assert [r.lot_id for r in mb.turned_critical([risk(value=0.5)], {"1.1": risk(value=0.4999)})] == ["1.1"]


def test_0_50_to_0_70_not_counted():
    assert mb.turned_critical([risk(value=0.7)], {"1.1": risk(value=0.5)}) == []


def test_0_50_to_0_49_not_counted():
    assert mb.turned_critical([risk(value=0.49)], {"1.1": risk(value=0.5)}) == []


def test_becoming_expired_counted():
    today = risk(value=0.2, flags=["expired"])
    assert [r.lot_id for r in mb.turned_critical([today], {"1.1": risk(value=0.1)})] == ["1.1"]


def test_absent_yesterday_critical_today_counted():
    assert [r.lot_id for r in mb.turned_critical([risk(value=0.8)], {})] == ["1.1"]


def test_none_today_not_counted():
    assert mb.turned_critical([risk(value=None, flags=["expired"])], {"1.1": risk(value=0.1)}) == []
