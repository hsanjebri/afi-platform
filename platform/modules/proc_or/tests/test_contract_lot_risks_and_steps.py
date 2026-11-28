from types import SimpleNamespace

import pytest

from modules.proc_contracts import contract as contracts
from modules.proc_or import contract, service
from modules.proc_or.contract import MAX_LOTS_PER_CALL, LotRiskFailure, ORSettings
from modules.proc_or.tests.helpers import AS_OF, lot

S = ORSettings(n_runs=300)


def _portfolio():
    return [
        lot(1, "opened", opening=-20),
        lot(2, "opened", lot_index=1, opening=-30),
        lot(2, "under_evaluation", lot_index=2, opening=-40, sent_for_evaluation=-10),
        lot(3, "opened", opening=-150),                                  # J120 past: expired
        lot(4, "published"),                                             # no opening, no J120
        lot(5, "opened", j120=30),                                       # J120 but no step date
        lot(6, "opened", opening=-20).model_copy(update={"j120": None}),  # opening, no J120
        lot(7, "signed", opening=-100, sent_for_evaluation=-80),
    ]


ALL_IDS = ["1", "2.1", "2.2", "3", "4", "5", "6", "7"]


@pytest.fixture
def portfolio(monkeypatch):
    lots = _portfolio()
    monkeypatch.setattr(service, "get_settings", lambda: SimpleNamespace(today=lambda: AS_OF))
    monkeypatch.setattr(contracts, "list_tenders", lambda: lots)
    monkeypatch.setattr(contracts, "list_plan", lambda: [])
    return lots


def _check_equal_to_per_tender(batch, settings):
    assert batch.failed == []
    for entry in batch.lots:
        n = int(entry.lot_id.split(".")[0])
        tr = contract.tender_risk(n, settings)
        assert entry.risk == next(r for r in tr.lots if r.lot_id == entry.lot_id)
        assert entry.critical_path == next((p for p in tr.critical_paths if p.lot_id == entry.lot_id), None)
        assert batch.run_info == tr.run


def test_each_lot_equals_the_per_tender_call(portfolio):
    batch = contract.lot_risks_and_steps(ALL_IDS, S)
    assert [e.lot_id for e in batch.lots] == ALL_IDS
    _check_equal_to_per_tender(batch, S)
    by = {e.lot_id: e for e in batch.lots}
    for k in ("4", "5", "6"):
        assert by[k].risk.risk is None
    assert "missing_j120" in by["4"].risk.flags and "missing_step_dates" in by["4"].risk.flags
    assert "missing_step_dates" in by["5"].risk.flags
    assert "missing_j120" in by["6"].risk.flags
    assert by["3"].risk.risk == 1.0 and by["3"].risk.simulated is False
    assert "not_open" in by["7"].risk.flags and by["7"].critical_path is None
    assert any(e.critical_path is not None and e.critical_path.remaining_bottleneck_step for e in batch.lots)
    explicit = contract.lot_risks_and_steps(ALL_IDS, S, lots=portfolio, as_of=AS_OF)
    assert explicit == batch


def test_default_settings_match_the_per_tender_call(portfolio):
    batch = contract.lot_risks_and_steps(["1", "2.1", "2.2"], None)
    assert batch.run_info.n_runs == 10_000 == contract.tender_risk(1).run.n_runs
    for n in (1, 2):
        tr = contract.tender_risk(n)
        assert batch.run_info.seed == tr.run.seed
    assert batch.run_info == contract.tender_risk(1).run
    by = {e.lot_id: e for e in batch.lots}
    for n in (1, 2):
        tr = contract.tender_risk(n)
        for r in tr.lots:
            assert by[r.lot_id].risk == r
            assert by[r.lot_id].critical_path == next((p for p in tr.critical_paths if p.lot_id == r.lot_id), None)


def test_figures_do_not_depend_on_the_other_lots_asked(portfolio):
    def ask(ids):
        return contract.lot_risks_and_steps(ids, S, lots=portfolio, as_of=AS_OF)

    alone, mixed, reverse = ask(["2.1"]), ask(["1", "2.1", "2.2"]), ask(["2.2", "2.1", "1"])
    pick = lambda b: next(e for e in b.lots if e.lot_id == "2.1")  # noqa: E731
    assert pick(alone) == pick(mixed) == pick(reverse)
    assert [e.lot_id for e in mixed.lots] == ["1", "2.1", "2.2"]
    assert [e.lot_id for e in reverse.lots] == ["2.2", "2.1", "1"]


def test_one_context_per_call(portfolio, monkeypatch):
    calls = {"ctx": 0, "read": 0}
    real_ctx = service.build_context

    def counting_ctx(*a, **kw):
        calls["ctx"] += 1
        return real_ctx(*a, **kw)

    def counting_read():
        calls["read"] += 1
        return portfolio

    monkeypatch.setattr(service, "build_context", counting_ctx)
    monkeypatch.setattr(contracts, "list_tenders", counting_read)
    batch = contract.lot_risks_and_steps(["1", "2.1", "2.2", "3"], S, lots=None)
    assert len(batch.lots) == 4
    assert calls == {"ctx": 1, "read": 1}


def test_bound_is_inclusive_and_checked_before_any_read(portfolio, monkeypatch):
    ids = ["1"] + [f"unknown-{i}" for i in range(MAX_LOTS_PER_CALL - 1)]
    batch = contract.lot_risks_and_steps(ids, S, lots=portfolio, as_of=AS_OF)
    assert [e.lot_id for e in batch.lots] == ["1"]
    assert len(batch.failed) == MAX_LOTS_PER_CALL - 1 and {f.error for f in batch.failed} == {"not_found"}

    def no_read():
        raise AssertionError("repository read before the bound check")

    monkeypatch.setattr(contracts, "list_tenders", no_read)
    with pytest.raises(ValueError):
        contract.lot_risks_and_steps(ids + ["one-too-many"], S, lots=None)


def test_repeated_id_is_refused(portfolio):
    with pytest.raises(ValueError):
        contract.lot_risks_and_steps(["1", "1"], S, lots=portfolio, as_of=AS_OF)


def test_a_lot_whose_path_fails_keeps_its_risk(portfolio, monkeypatch, caplog):
    real = service.critical_path

    def flaky(t, *a, **kw):
        if t.id == "2.1":
            raise ZeroDivisionError("secret detail")
        return real(t, *a, **kw)

    monkeypatch.setattr(service, "critical_path", flaky)
    with caplog.at_level("DEBUG"):
        batch = contract.lot_risks_and_steps(["1", "2.1", "2.2", "99"], S, lots=portfolio, as_of=AS_OF)
    assert [e.lot_id for e in batch.lots] == ["1", "2.1", "2.2"]
    entry = batch.lots[1]
    assert entry.critical_path is None and entry.path_error == "ZeroDivisionError"
    assert contract.blocking_step_of(entry) is None
    assert entry.risk == contract.lot_risks_for(["2.1"], S, lots=portfolio, as_of=AS_OF).risks[0]
    assert [e.path_error for e in (batch.lots[0], batch.lots[2])] == [None, None]
    assert batch.failed == [LotRiskFailure(lot_id="99", error="not_found")]
    text = caplog.text
    assert "2.1" in text and "ZeroDivisionError" in text and "secret detail" not in text
    for record in caplog.records:
        assert record.exc_info is None and record.exc_text is None
    empty = contract.lot_risks_and_steps([], S, lots=portfolio, as_of=AS_OF)
    assert empty.lots == [] and empty.failed == [] and empty.run_info.n_runs == 300


def test_a_lot_whose_risk_fails_is_reported_not_raised(portfolio, monkeypatch, caplog):
    real = service.lot_risk

    def flaky(t, *a, **kw):
        if t.id == "2.1":
            raise ZeroDivisionError("secret detail")
        return real(t, *a, **kw)

    monkeypatch.setattr(service, "lot_risk", flaky)
    with caplog.at_level("DEBUG"):
        batch = contract.lot_risks_and_steps(["1", "2.1", "2.2"], S, lots=portfolio, as_of=AS_OF)
    assert [e.lot_id for e in batch.lots] == ["1", "2.2"]
    assert batch.failed == [LotRiskFailure(lot_id="2.1", error="ZeroDivisionError")]
    assert "secret detail" not in caplog.text
