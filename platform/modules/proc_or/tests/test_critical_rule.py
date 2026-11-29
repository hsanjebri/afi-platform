"""The critical-lot rule: threshold boundary, expired flag, unknown risk, and the display order."""
from datetime import date

from modules.proc_or import critical
from modules.proc_or.contract import LotRisk

J120 = date(2026, 12, 31)


def risk(lot_id: str = "1.1", value: float | None = 0.8, days_left: int | None = 20, flags=()) -> LotRisk:
    n = int(lot_id.split(".")[0])
    return LotRisk(lot_id=lot_id, n=n, lot=None, status="published", j120=J120, days_left=days_left,
                   risk=value, simulated=True, current_step="opening", elapsed_days=None, flags=list(flags))


def test_risk_0_4999_is_not_critical():
    assert critical.is_critical(risk(value=0.4999)) is False


def test_risk_0_5_is_critical():
    assert critical.is_critical(risk(value=0.5)) is True


def test_expired_flag_is_critical_at_low_risk():
    assert critical.is_critical(risk(value=0.10, flags=["expired"])) is True


def test_none_risk_is_never_critical_even_if_expired():
    assert critical.is_critical(risk(value=None, flags=["expired"])) is False


def test_rank_orders_by_risk_then_days_left_then_lot_id():
    ranked = critical.rank_critical([
        risk("5.1", 0.7, None),
        risk("2.10", 0.7, 5),
        risk("2.9", 0.7, 5),
        risk("4.1", 0.7, 3),
        risk("3.1", 0.95, 30),
    ])
    assert [r.lot_id for r in ranked] == ["3.1", "4.1", "2.9", "2.10", "5.1"]


def test_rank_drops_non_critical():
    ranked = critical.rank_critical([risk("1.1", 0.49), risk("2.1", 0.5), risk("3.1", None, flags=["expired"])])
    assert [r.lot_id for r in ranked] == ["2.1"]
