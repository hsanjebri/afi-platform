"""`rassed notify-test --role ...` and the worker's notification step (#47), with the fake notifier."""
from app import worker
from app.cli import main
from modules.proc_contracts import notify, service
from modules.proc_contracts.adapters.fake_notifier import FakeNotifier
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.tests.helpers import lot


def use(monkeypatch, notifier):
    monkeypatch.setattr(notify, "_default_notifier", lambda: (notifier, "https://rassed.example.test"))


def test_notify_test_sends_one_test_message(monkeypatch, capsys):
    fake = FakeNotifier()
    use(monkeypatch, fake)
    assert main(["notify-test", "--role", "director_general"]) == 0
    assert capsys.readouterr().out.strip() == "Message TEST envoyé au rôle director_general."
    ((role, text),) = fake.sent
    assert role == "director_general" and text.startswith("TEST · Rassed")


def test_notify_test_not_configured(monkeypatch, capsys):
    use(monkeypatch, None)
    assert main(["notify-test", "--role", "director_general"]) == 2
    assert capsys.readouterr().err.startswith("Refusé : Telegram non configuré")


def test_notify_test_failure(monkeypatch, capsys):
    monkeypatch.setattr(notify.time, "sleep", lambda s: None)
    use(monkeypatch, FakeNotifier(fail={"director_general": 9}))
    assert main(["notify-test", "--role", "director_general"]) == 1
    assert "échec après 3 essais (HTTP 502)" in capsys.readouterr().err


def test_daily_alerts_notifies_after_the_sync(monkeypatch):
    repo = InMemoryRepository([lot(1, "approved_waiting_signature", opening=-30 - 121, board_date=-60)])
    monkeypatch.setattr(service, "repository", lambda: repo)
    fake = FakeNotifier()
    use(monkeypatch, fake)
    summary = worker.daily_alerts.run()
    assert summary["raised"] == 1 and summary["notifications"]["sent"] == 1
    assert [r for r, _ in fake.sent] == ["director_general"]          # escalation audience
    again = worker.daily_alerts.run()                                    # same day: nothing new
    assert again["notifications"]["sent"] == 0 and len(fake.sent) == 1


def test_daily_alerts_survives_a_notification_crash(monkeypatch):
    repo = InMemoryRepository([lot(1, "approved_waiting_signature", opening=-30 - 121, board_date=-60)])
    monkeypatch.setattr(service, "repository", lambda: repo)

    def crash():
        raise RuntimeError("settings broken")
    monkeypatch.setattr(notify, "_default_notifier", crash)
    summary = worker.daily_alerts.run()
    assert summary["raised"] == 1 and summary["notifications"] is None
    assert len(repo.list_stored_alerts()) == 1                           # the sync is kept


def test_daily_alerts_not_configured(monkeypatch):
    monkeypatch.setattr(service, "repository", lambda: InMemoryRepository([]))
    summary = worker.daily_alerts.run()                                   # conftest: no token
    assert summary["notifications"]["configured"] is False
