import pytest
from fastapi.testclient import TestClient

from app.voice import app as voice_app
from app.worker import celery, ping


def test_voice_entry_point_health():
    body = TestClient(voice_app).get("/health").json()
    assert body["module"] == "voice" and body["status"] == "stub"


def test_worker_has_ping_task():
    assert "platform.ping" in celery.tasks
    assert ping.run() == "pong"  # run the task body in-process, no broker needed


@pytest.mark.afi_data
def test_daily_alerts_task_publishes_on_bus():
    from kernel.events import bus

    from app.worker import daily_alerts

    seen = []
    bus.subscribe("proc_contracts.alert_raised", seen.append)
    try:
        summary = daily_alerts.run()  # as of 2026-11-27 (conftest)
    finally:
        bus.unsubscribe("proc_contracts.alert_raised", seen.append)
    assert summary == {"alerts": 13, "by_level": {"escalation": 12, "due": 1}}
    assert len(seen) == 13 and seen[0].source == "proc_contracts"
    assert celery.conf.beat_schedule["rassed-daily-alerts"]["task"] == "proc_contracts.daily_alerts"


def test_cli_alerts_and_refused_step(capsys):
    from app.cli import main
    assert main(["record-step", "12", "evaluation_report", "2026-11-27", "--by", "X"]) == 2
    assert "confirmation humaine" in capsys.readouterr().err


@pytest.mark.afi_data
def test_cli_or_backtest(capsys):
    from app.cli import main
    assert main(["or-backtest", "1", "2", "3", "4", "5", "77", "--as-of", "2026-07-15", "--json"]) == 0
    out = capsys.readouterr().out
    assert "Score de Brier" in out and "< 1 % (simulé)" in out and "AO 77 : introuvable" in out
    assert main(["or-backtest", "--as-of", "2026-12-31", "--truth-date", "2026-11-27", "--json"]) == 2
