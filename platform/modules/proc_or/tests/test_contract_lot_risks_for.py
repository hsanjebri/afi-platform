import pytest

from modules.proc_or import contract, service
from modules.proc_or.contract import ORSettings
from modules.proc_or.tests.helpers import lot

S = ORSettings(n_runs=200)


def _portfolio():
    return [lot(1, "opened", opening=-20), lot(2, "under_evaluation", opening=-40, sent_for_evaluation=-10),
            lot(3, "opened", opening=-5)]


def test_one_failing_lot_does_not_fail_the_batch(monkeypatch):
    real = service.lot_risk

    def flaky(t, *a, **kw):
        if t.id == "2":
            raise ZeroDivisionError("secret detail")
        return real(t, *a, **kw)

    monkeypatch.setattr(service, "lot_risk", flaky)
    batch = contract.lot_risks_for(["1", "2", "3"], S, lots=_portfolio())
    assert [r.lot_id for r in batch.risks] == ["1", "3"]
    assert [(f.lot_id, f.error) for f in batch.failed] == [("2", "ZeroDivisionError")]


def test_unknown_id_is_reported_not_found():
    batch = contract.lot_risks_for(["99"], S, lots=_portfolio())
    assert batch.risks == []
    assert [(f.lot_id, f.error) for f in batch.failed] == [("99", "not_found")]


def test_empty_ids_returns_run_info():
    batch = contract.lot_risks_for([], S, lots=_portfolio())
    assert batch.risks == [] and batch.failed == []
    assert batch.run_info.n_runs == 200 and batch.run_info.seed == S.seed


def test_requesting_only_dated_lots_ignores_undated_ones():
    lots = _portfolio() + [lot(8, "published"), lot(9, "opened")]
    batch = contract.lot_risks_for(["1", "2", "3"], S, lots=lots)
    assert [r.lot_id for r in batch.risks] == ["1", "2", "3"] and batch.failed == []


def test_batch_matches_open_lot_risks_for_same_lot():
    lots = _portfolio()
    batch = contract.lot_risks_for(["1"], S, lots=lots)
    ctx = service.build_context(S, lots=lots)
    ref = next(r for r in service.open_lot_risks(S, ctx)[0] if r.lot_id == "1")
    got = batch.risks[0]
    assert (got.signature_p10, got.signature_p50, got.signature_p90, got.risk) == (
        ref.signature_p10, ref.signature_p50, ref.signature_p90, ref.risk)
