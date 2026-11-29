"""Zone forecast view: grouping, permissions and the proc_or oracle (two-valued bootstrap, fixed delay)."""
from datetime import timedelta

import pytest

from modules.insights import dashboard_forecast
from modules.insights.contract import DashboardFilters
from modules.insights.dashboard_forecast import rassed_forecast
from modules.insights.tests.dashboard_helpers import AS_OF, lot
from modules.proc_contracts.contract import TenderLot
from modules.proc_or import contract as proc_or
from modules.proc_or.contract import ORSettings

SETTINGS = ORSettings(n_runs=20_000, seed=42, use_session_calendars=False, signature_delay_days=(3, 3))
AT_COMMISSION = dict(tuneps_insertion=0, opening=0, sent_for_evaluation=0, evaluation_report=0,
                     commission_submission=0)


@pytest.fixture(autouse=True)
def oracle_settings(monkeypatch):
    monkeypatch.setattr(dashboard_forecast, "OR_SETTINGS", SETTINGS)


def history(board_gaps=(5, 25, 25, 25, 25), drop: dict[int, str] | None = None) -> list[TenderLot]:
    """Signed lots of distinct tenders elsewhere, all dates in the past."""
    out = []
    for i, gap in enumerate(board_gaps):
        steps = dict(tuneps_insertion=-300, opening=-290, sent_for_evaluation=-280, evaluation_report=-270,
                     commission_submission=-260, board_date=-260 + gap, signature_date=-260 + gap + 4)
        if drop and i in drop:
            steps.pop(drop[i])
        out.append(lot(900 + i, "signed", zone="hist", governorate="H", **steps))
    return out


def open_lot(n: int, zone: str = "Z1", governorate: str | None = "G1", status: str = "at_commission", **over):
    steps = {**AT_COMMISSION, **over}
    return lot(n, status, zone=zone, governorate=governorate, **{k: v for k, v in steps.items() if v is not None})


def view(lots, include_risk=True, filters=None):
    return rassed_forecast(filters or DashboardFilters(), include_risk, AS_OF, lots=lots)


def zone_of(result, zone, governorate="G1"):
    return next(z for z in result.zones if z.zone == zone and z.governorate == governorate)


def at(offset):
    return AS_OF + timedelta(days=offset)


def dates(z):
    return z.forecast.p10, z.forecast.p50, z.forecast.p90


def test_zone_oracle():
    lots = history() + [open_lot(1), open_lot(2), open_lot(3, zone="Z2")]
    result = view(lots)
    assert dates(zone_of(result, "Z1")) == (at(28), at(28), at(28))
    assert dates(zone_of(result, "Z2")) == (at(8), at(28), at(28))
    assert result.risk_access == "full" and result.n_runs == 20_000 and result.seed == 42
    assert result.thin_threshold == 5
    z1 = zone_of(result, "Z1")
    assert (z1.lots, z1.open_lots, z1.forecast.forecast_lots) == (2, 2, 2)


def test_restricted_reader_gets_no_zone_and_no_simulation(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("simulation must not run")

    monkeypatch.setattr(proc_or, "completion_forecast", boom)
    result = view(history() + [open_lot(1)], include_risk=False)
    assert result.risk_access == "restricted" and result.zones == []
    assert result.n_runs is None and result.seed is None and result.thin_threshold is None


def test_zone_with_only_signed_lots_has_no_dates():
    signed = lot(5, "signed", zone="Z3", governorate="G1", opening=-20, signature_date=-1)
    z = zone_of(view(history() + [open_lot(1), signed]), "Z3")
    assert z.lots == 1 and z.open_lots == 0
    assert dates(z) == (None, None, None) and z.forecast.forecast_lots == 0


def test_zone_filter_matching_nothing_gives_no_zone():
    result = view(history() + [open_lot(1)], filters=DashboardFilters(zone="nowhere"))
    assert result.zones == [] and result.risk_access == "full"


def test_four_vs_five_history_cases_propagates_label():
    five = zone_of(view(history() + [open_lot(1)]), "Z1").forecast
    assert five.simulated is False and five.label is None and five.thin_steps == []
    four = zone_of(view(history(drop={1: "commission_submission"}) + [open_lot(1)]), "Z1").forecast
    assert four.simulated is True and four.label == "simulé" and four.thin_steps == ["board_date"]


def test_bad_lot_counted_and_zone_still_forecast():
    out_of_order = open_lot(2, sent_for_evaluation=0, evaluation_report=-1)
    with_signature = open_lot(3, board_date=1, signature_date=2)
    z = zone_of(view(history() + [open_lot(1), out_of_order, with_signature]), "Z1")
    assert z.forecast.not_forecast == {"out_of_order": 1, "inconsistent": 1}
    assert z.forecast.forecast_lots == 1 and z.open_lots == 3
    assert dates(z) == (at(8), at(28), at(28))


def test_raising_lot_counted_and_zone_still_forecast():
    z = zone_of(view(history() + [open_lot(1), open_lot(-1)]), "Z1")
    assert z.forecast.not_forecast == {"simulation_error": 1} and z.forecast.forecast_lots == 1
    assert dates(z) == (at(8), at(28), at(28))


def test_same_zone_name_in_two_governorates_stays_two_zones():
    lots = history() + [open_lot(1, zone="Same", governorate="G1"), open_lot(2, zone="Same", governorate="G2")]
    result = view(lots, filters=DashboardFilters(zone="Same"))
    assert [(z.governorate, z.zone) for z in result.zones] == [("G1", "Same"), ("G2", "Same")]
    assert all(z.lots == 1 and z.forecast.forecast_lots == 1 for z in result.zones)
    assert dates(zone_of(result, "Same", "G1")) == (at(8), at(28), at(28))


def test_lot_without_location_is_grouped_under_unset():
    result = view(history() + [open_lot(1, zone=None, governorate=None)])
    unlocated = next(z for z in result.zones if z.governorate is None)
    assert unlocated.zone == "unset" and unlocated.forecast.forecast_lots == 1
