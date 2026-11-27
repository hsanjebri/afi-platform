from fastapi.testclient import TestClient

from app.voice import app as voice_app
from app.worker import celery, ping


def test_voice_entry_point_health():
    body = TestClient(voice_app).get("/health").json()
    assert body["module"] == "voice" and body["status"] == "stub"


def test_worker_has_ping_task():
    assert "platform.ping" in celery.tasks
    assert ping.run() == "pong"  # run the task body in-process, no broker needed


def test_daily_alerts_task_stores_and_publishes_only_changes(monkeypatch):
    """The daily task stores alerts (sync_alerts); a second run the same day publishes nothing."""
    from kernel.events import bus
    from modules.proc_contracts import service
    from modules.proc_contracts.adapters.memory import InMemoryRepository
    from modules.proc_contracts.tests.helpers import lot

    from app.worker import daily_alerts

    repo = InMemoryRepository([
        lot(1, "approved_waiting_signature", opening=-30 - 121, board_date=-60),   # J120 30 days ago
        lot(2, "under_evaluation", opening=-121, sent_for_evaluation=-110),          # J120 today
    ])
    monkeypatch.setattr(service, "repository", lambda: repo)
    seen = []
    bus.subscribe("proc_contracts.alert_raised", seen.append)
    try:
        first = daily_alerts.run()  # as of 2026-11-27 (conftest)
        second = daily_alerts.run()
    finally:
        bus.unsubscribe("proc_contracts.alert_raised", seen.append)
    assert (first["raised"], first["published"], first["by_level"]) == (2, 2, {"escalation": 1, "due": 1})
    assert (second["raised"], second["published"], second["unchanged"]) == (0, 0, 2)
    assert len(seen) == 2 and {e.payload["change"] for e in seen} == {"raised"}
    assert len(repo.list_stored_alerts()) == 2
    assert celery.conf.beat_schedule["rassed-daily-alerts"]["task"] == "proc_contracts.daily_alerts"


def test_cli_alerts_and_refused_step(capsys):
    from app.cli import main
    assert main(["record-step", "12", "evaluation_report", "2026-11-27", "--by", "X"]) == 2
    assert "confirmation humaine" in capsys.readouterr().err


def test_cli_or_backtest(capsys):
    from app.cli import main
    # Truth date defaults to the reference date 2026-11-27. On 2026-10-01 fourteen lots of tenders 101 to
    # 118 are open (risks simulated, so "(simulé)" appears); tender 77 does not exist.
    args = ["or-backtest", *map(str, range(101, 119)), "77", "--as-of", "2026-10-01", "--json"]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "Score de Brier" in out and "(simulé)" in out and "AO 77 : introuvable" in out
    assert main(["or-backtest", "--as-of", "2026-12-31", "--truth-date", "2026-11-27", "--json"]) == 2
