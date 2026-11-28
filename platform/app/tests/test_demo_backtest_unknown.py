"""The demo backtest report prints a lot whose outcome is unknown (J120 missing) without raising."""
from datetime import datetime

from app.demo import OUTCOME_FR, backtest_report
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import TenderLot


def _dt(day: str) -> datetime:
    return datetime.fromisoformat(day)


def test_backtest_report_prints_unknown_row(monkeypatch, capsys):
    ok = TenderLot(id="1", n=1, status="approved_waiting_signature", tuneps_insertion=_dt("2026-01-05"),
                   opening=_dt("2026-02-01"), board_date=_dt("2026-03-01"), j120=_dt("2026-06-02"))
    undated = TenderLot(id="2", n=2, status="opened", tuneps_insertion=_dt("2026-01-05"),
                        opening=_dt("2026-02-01"), j120=None)
    monkeypatch.setattr(contracts, "list_tenders", lambda: [ok, undated])
    assert OUTCOME_FR["unknown"] == "inconnu (J120 manquant)"
    backtest_report([1, 2], _dt("2026-02-10").date(), _dt("2026-07-01").date(), None)
    out = capsys.readouterr().out
    assert "lot 2" in out and "inconnu (J120 manquant)" in out
