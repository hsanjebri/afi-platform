import random
from datetime import timedelta

import pytest

from modules.proc_contracts.contract import TenderLot
from modules.proc_or import contract as or_contract
from modules.proc_or import forecast as forecast_mod
from modules.proc_or.contract import MAX_FORECAST_LOTS, ORSettings, completion_forecast
from modules.proc_or.tests.helpers import AS_OF, lot

SETTINGS = ORSettings(n_runs=20_000, seed=42, use_session_calendars=False, signature_delay_days=(3, 3))


def history(board_gaps=(5, 25, 25, 25, 25), drop: dict[int, str] | None = None) -> list[TenderLot]:
    """Signed lots of distinct tenders, all dates in the past; board gap from commission as given."""
    out = []
    for i, gap in enumerate(board_gaps):
        steps = dict(tuneps_insertion=-300, opening=-290, sent_for_evaluation=-280, evaluation_report=-270,
                     commission_submission=-260, board_date=-260 + gap, signature_date=-260 + gap + 4)
        if drop and i in drop:
            steps.pop(drop[i])
        out.append(lot(900 + i, "signed", **steps))
    return out


def open_lot(n: int, **over) -> TenderLot:
    steps = dict(tuneps_insertion=0, opening=0, sent_for_evaluation=0, evaluation_report=0,
                 commission_submission=0)
    status = over.pop("status", "at_commission")
    steps.update({k: v for k, v in over.items() if k != "j120"})
    steps = {k: v for k, v in steps.items() if v is not None}
    return lot(n, status, j120=over.get("j120", 121), **steps)


def run(groups, lots, hist=None):
    return completion_forecast(groups, (hist if hist is not None else history()) + lots, AS_OF, SETTINGS)


def dates(g):
    return g.p10, g.p50, g.p90


def at(offset):
    return AS_OF + timedelta(days=offset)


def test_oracle_single_lot():
    g = run({"z": ["1"]}, [open_lot(1)]).groups[0]
    assert dates(g) == (at(8), at(28), at(28))
    assert g.forecast_lots == 1 and g.not_forecast == {}


def test_oracle_group_is_quantile_of_run_maximum():
    g = run({"z": ["1", "2"]}, [open_lot(1), open_lot(2)]).groups[0]
    assert dates(g) == (at(28), at(28), at(28))


def test_five_cases_per_step_is_not_simulated():
    res = run({"z": ["1"]}, [open_lot(1)])
    g = res.groups[0]
    assert res.observed_samples["board_date"] == 5 and res.observed_samples["signature_date"] == 5
    assert res.thin_threshold == 5
    assert g.simulated is False and g.label is None and g.thin_steps == []


def test_four_cases_on_one_step_is_simulated():
    res = run({"z": ["1"]}, [open_lot(1)], history(drop={1: "commission_submission"}))
    g = res.groups[0]
    assert res.observed_samples["board_date"] == 4
    assert res.observed_samples["signature_date"] == 5
    assert g.simulated is True and g.label == "simulé" and g.thin_steps == ["board_date"]


def test_thin_step_already_passed_does_not_label():
    hist = history(drop={0: "sent_for_evaluation", 1: "sent_for_evaluation"})
    res = run({"z": ["1"]}, [open_lot(1)], hist)
    assert res.observed_samples["sent_for_evaluation"] < 5
    assert res.groups[0].simulated is False and res.groups[0].thin_steps == []


def test_missing_opening_is_not_forecast():
    g = run({"z": ["1", "2"]}, [open_lot(1), open_lot(2, opening=None)]).groups[0]
    assert g.not_forecast == {"missing_dates": 1} and g.forecast_lots == 1


def test_gap_between_dated_steps_is_not_forecast():
    g = run({"z": ["1", "2"]}, [open_lot(1), open_lot(2, sent_for_evaluation=None)]).groups[0]
    assert g.not_forecast == {"missing_dates": 1} and g.forecast_lots == 1
    assert dates(g) == (at(8), at(28), at(28))


def test_out_of_order_dates_are_not_forecast():
    bad = open_lot(2, sent_for_evaluation=0, evaluation_report=-1, commission_submission=0)
    g = run({"z": ["1", "2"]}, [open_lot(1), bad]).groups[0]
    assert g.not_forecast == {"out_of_order": 1} and g.forecast_lots == 1


def test_equal_consecutive_dates_are_forecast():
    g = run({"z": ["1"]}, [open_lot(1)]).groups[0]
    assert g.forecast_lots == 1 and g.not_forecast == {}


def test_open_status_with_signature_date_is_not_forecast_and_zone_still_forecast():
    c = open_lot(3, board_date=1, signature_date=2)
    g = run({"z": ["1", "3"]}, [open_lot(1), c]).groups[0]
    assert g.not_forecast == {"inconsistent": 1} and g.forecast_lots == 1
    assert dates(g) == (at(8), at(28), at(28))


def test_approved_waiting_signature_without_board_date_is_inconsistent():
    c = open_lot(3, status="approved_waiting_signature")
    g = run({"z": ["1", "3"]}, [open_lot(1), c]).groups[0]
    assert g.not_forecast == {"inconsistent": 1} and g.forecast_lots == 1
    assert dates(g) == (at(8), at(28), at(28))


def test_status_behind_its_dates_is_inconsistent():
    c = open_lot(3, status="opened", board_date=1)
    g = run({"z": ["1", "3"]}, [open_lot(1), c]).groups[0]
    assert g.not_forecast == {"inconsistent": 1} and g.forecast_lots == 1


def test_lot_raising_inside_simulation_is_counted(monkeypatch):
    bad = open_lot(-1)
    g = run({"z": ["1", "-1"]}, [open_lot(1), bad]).groups[0]
    assert g.not_forecast == {"simulation_error": 1} and g.forecast_lots == 1
    assert dates(g) == (at(8), at(28), at(28))

    real = forecast_mod.simulate_lot

    def boom(lot_, *a, **k):
        if lot_.id == "2":
            raise RuntimeError("boom")
        return real(lot_, *a, **k)

    monkeypatch.setattr(forecast_mod, "simulate_lot", boom)
    g = run({"z": ["1", "2"]}, [open_lot(1), open_lot(2)]).groups[0]
    assert g.not_forecast == {"simulation_error": 1} and g.forecast_lots == 1
    assert dates(g) == (at(8), at(28), at(28))


def test_expired_and_not_open_are_counted_apart():
    lots = [open_lot(1), open_lot(2, j120=-1), open_lot(3, j120=0),
            lot(4, "signed", tuneps_insertion=-30, opening=-20, sent_for_evaluation=-10,
                evaluation_report=-8, commission_submission=-6, board_date=-4, signature_date=-2),
            lot(5, "signed", tuneps_insertion=-30)]
    g = run({"z": ["1", "2", "3", "4", "5"]}, lots).groups[0]
    assert g.not_forecast == {"expired": 1, "not_open": 2}
    assert g.forecast_lots == 2


def test_empty_group_has_no_dates():
    res = run({"skipped": ["4"], "none": []},
              [lot(4, "signed", tuneps_insertion=-30, opening=-20)])
    for g in res.groups:
        assert g.forecast_lots == 0 and dates(g) == (None, None, None)
        assert g.simulated is False and g.label is None
    assert res.groups[0].not_forecast == {"not_open": 1} and res.groups[1].lots == 0


def test_same_seed_same_result_any_order():
    lots = [open_lot(1), open_lot(2), open_lot(3), open_lot(4, board_date=-1)]
    base = {"a": ["1", "2"], "b": ["3", "4", "1"]}
    first = run(base, lots)
    ids = {k: random.Random(7).sample(v, len(v)) for k, v in base.items()}
    second = run(dict(reversed(list(ids.items()))), list(reversed(lots)))
    assert {g.key: g for g in first.groups} == {g.key: g for g in second.groups}
    assert first == run(base, lots)


def test_unknown_or_repeated_id_raises():
    with pytest.raises(ValueError):
        run({"z": ["1", "nope"]}, [open_lot(1)])
    with pytest.raises(ValueError):
        run({"z": ["1", "1"]}, [open_lot(1)])


def test_too_many_lots_raises():
    lots = [open_lot(i) for i in range(1, MAX_FORECAST_LOTS + 2)]
    with pytest.raises(ValueError):
        run({"z": [t.id for t in lots]}, lots, [])
    assert or_contract.MAX_FORECAST_LOTS == 1000
