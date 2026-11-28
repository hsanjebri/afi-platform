"""Telegram alert notifications (#47) with the fake notifier, in-memory store, synthetic lots only."""
import logging
import re
from datetime import timedelta

import pytest

from modules.audit import contract as audit
from modules.proc_contracts import notify
from modules.proc_contracts.adapters.fake_notifier import FakeNotifier
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.service import acknowledge_alert, get_alert_history, list_stored_alerts, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot

BASE = "https://rassed.example.test"
AWARDEE, AMOUNT, OBJECT = "Société Fictive Alpha SARL", 1234567.891, "Acquisition de matériel fictif"


def day(k: int):
    return AS_OF + timedelta(days=k)


def j120_in(days: int, n: int = 1, status: str = "under_evaluation", lot_index=None, **steps):
    """A lot whose J120 falls `days` after AS_OF, with a name and an amount that must never be sent."""
    return lot(n, status, lot_index, opening=days - 121, sent_for_evaluation=days - 110,
               awardee=AWARDEE, amount_tnd=AMOUNT, object=OBJECT, **steps)


def run(repo, k, fake, sleeps=None):
    """The worker's two steps for day k: sync, then notify."""
    sync_alerts(day(k), repo)
    return notify.notify_alerts(day(k), repo, fake, BASE, sleep=(sleeps.append if sleeps is not None else _no_wait))


def _no_wait(_s):
    pass


def actions(repo, alert_id=1):
    return [h.action for h in get_alert_history(alert_id, repo)]


# ---- text per level ------------------------------------------------------------------------
@pytest.mark.parametrize("k, level, days_text", [
    (0, "reminder", "dans 3 jours"),
    (3, "due", "aujourd'hui (0 jour restant)"),
    (4, "overdue", "dépassée de 1 jour"),
    (9, "escalation", "dépassée de 6 jours"),
])
def test_text_per_level(k, level, days_text):
    repo = InMemoryRepository([j120_in(3, 11, lot_index=2)])
    sync_alerts(day(k), repo)
    (a,) = list_stored_alerts(repo=repo)
    assert a.level == level
    text = notify.alert_text(a, BASE)
    lines = text.split("\n")
    assert lines[0] == f"Rassed · {notify.LEVEL_TITLE[level]}"
    assert lines[1] == "AO 11, lot 2 : J120, fin de validité des offres"
    assert lines[2] == f"Échéance : {day(3):%d/%m/%Y}, {days_text}"
    assert lines[3].startswith("Règle contractuelle")
    assert lines[4] == BASE + "/fr/rassed/alerts"
    assert lines[5] == notify.FOOTER
    assert len(text) < 400                           # short


def test_text_for_one_day_left_and_single_lot_tender():
    repo = InMemoryRepository([j120_in(1, 7)])
    sync_alerts(day(0), repo)
    (a,) = list_stored_alerts(repo=repo)
    text = notify.alert_text(a)
    assert "AO 7 : J120" in text and "dans 1 jour\n" in text and "http" not in text   # no base URL: no link


def test_art72_text_names_the_article_and_rule_type():
    repo = InMemoryRepository([lot(5, "at_commission", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80,
                                   evaluation_report=-40, commission_submission=-30)])
    sync_alerts(day(0), repo)
    art72 = next(a for a in list_stored_alerts(repo=repo) if a.milestone == "control_commission_opinion")
    text = notify.alert_text(art72)
    assert "avis de la commission de contrôle (art. 72)" in text and "Règle légale" in text


def test_no_amount_name_or_object_in_any_message():
    repo = InMemoryRepository([
        j120_in(3, 1), j120_in(0, 2), j120_in(-2, 3, "approved_waiting_signature", board_date=-20),
        j120_in(-30, 4, "approved_waiting_signature", board_date=-60), j120_in(20, 5, lot_index=3),
        lot(6, "at_commission", tuneps_insertion=-120, opening=-90, sent_for_evaluation=-80, evaluation_report=-40,
            commission_submission=-30, awardee=AWARDEE, amount_tnd=AMOUNT, object=OBJECT),
    ])
    fake = FakeNotifier()
    run(repo, 0, fake)
    run(repo, 5, fake)
    assert len(fake.sent) >= 8
    for _, text in fake.sent:
        for word in ("Société", "Fictive", "SARL", "matériel", "TND", "DT", "1234", "234 567", "567"):
            assert word not in text
        # only dates (dd/mm/yyyy), day counts, tender / lot numbers and article 72 may hold digits
        rest = re.sub(r"\d{2}/\d{2}/\d{4}|AO \d+(, lot \d+)?|\d+ jours?|J\d+|art\. 72|0 jour", "", text)
        assert not re.search(r"\d", rest.replace(BASE, "")), text


# ---- what is sent -------------------------------------------------------------------------------
def test_new_alert_sends_one_message_per_audience_role_and_records_it():
    repo = InMemoryRepository([j120_in(3)])
    fake = FakeNotifier()
    report = run(repo, 0, fake)                                 # reminder: procurement officer only
    assert [r for r, _ in fake.sent] == ["procurement_officer"]
    assert (report.configured, report.sent, report.failed) == (True, 1, 0)
    (h_raised, h_sent) = get_alert_history(1, repo)
    assert (h_raised.action, h_sent.action, h_sent.by) == ("raised", "notified", None)
    assert h_sent.note == "Telegram : message envoyé au rôle procurement_officer (niveau rappel)."
    assert len(h_sent.action) <= 16


def test_level_change_sends_to_the_new_audience():
    repo = InMemoryRepository([j120_in(3)])
    fake = FakeNotifier()
    run(repo, 0, fake)
    run(repo, 4, fake)                                          # overdue: officer and director general
    assert [r for r, _ in fake.sent] == ["procurement_officer", "procurement_officer", "director_general"]
    assert actions(repo) == ["raised", "notified", "level_changed", "notified", "notified"]


def test_alert_only_seen_again_sends_nothing():
    repo = InMemoryRepository([j120_in(5)])
    fake = FakeNotifier()
    run(repo, 0, fake)
    sent = list(fake.sent)
    report = run(repo, 1, fake)                                 # same level, a day later
    assert fake.sent == sent and report.sent == 0
    assert actions(repo) == ["raised", "notified"]


def test_alert_active_again_after_being_closed_sends_nothing():
    """`seen_again` (active again after a resolution) is not a new alert nor a level change."""
    repo = InMemoryRepository([j120_in(3)])
    fake = FakeNotifier()
    run(repo, 0, fake)
    repo.lots["1"] = repo.lots["1"].model_copy(update={"status": "signed"})
    run(repo, 1, fake)
    repo.lots["1"] = repo.lots["1"].model_copy(update={"status": "under_evaluation"})
    run(repo, 2, fake)
    assert actions(repo) == ["raised", "notified", "resolved", "seen_again"]
    assert len(fake.sent) == 1


def test_idempotent_the_same_day():
    repo = InMemoryRepository([j120_in(3, 1), j120_in(-30, 2, "approved_waiting_signature", board_date=-60)])
    fake = FakeNotifier()
    first = run(repo, 0, fake)
    history = list(repo.history)
    second = run(repo, 0, fake)
    third = notify.notify_alerts(day(0), repo, FakeNotifier(), BASE, sleep=_no_wait)
    assert first.sent == 2 and (second.sent, second.already_sent) == (0, 2) and third.sent == 0
    assert repo.history == history


def test_acknowledged_status_is_kept_by_a_send():
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    acknowledge_alert(1, "Responsable achats", None, repo)
    notify.notify_alerts(day(0), repo, FakeNotifier(), sleep=_no_wait)
    (a,) = list_stored_alerts(repo=repo)
    assert a.status == "acknowledged"


def test_role_without_a_chat_is_skipped_and_counted(caplog):
    repo = InMemoryRepository([j120_in(-30, 2, "approved_waiting_signature", board_date=-60)])   # escalation
    fake = FakeNotifier(roles=("procurement_officer",))
    with caplog.at_level(logging.INFO, logger="modules.proc_contracts.notify"):
        report = run(repo, 0, fake)
    assert fake.sent == [] and report.no_chat == 1
    assert "director_general" in caplog.text


# ---- failures -------------------------------------------------------------------------------
def test_retry_then_success():
    repo = InMemoryRepository([j120_in(3)])
    fake, sleeps = FakeNotifier(fail={"procurement_officer": 2}), []
    report = run(repo, 0, fake, sleeps)
    assert fake.attempts == ["procurement_officer"] * 3 and len(fake.sent) == 1
    assert sleeps == [1.0, 2.0] and report.sent == 1
    assert actions(repo) == ["raised", "notified"]


def test_two_retries_then_failure_recorded():
    repo = InMemoryRepository([j120_in(-30, 2, "approved_waiting_signature", board_date=-60)])   # escalation
    fake, sleeps = FakeNotifier(fail={"director_general": 99}), []
    report = run(repo, 0, fake, sleeps)
    assert fake.attempts == ["director_general"] * 3 and fake.sent == []
    assert sleeps == [1.0, 2.0] and (report.sent, report.failed) == (0, 1)
    (_, failed) = get_alert_history(1, repo)
    assert failed.action == "notify_failed"
    assert failed.note == "Telegram : échec de l'envoi au rôle director_general après 3 essais (HTTP 502)."


def test_failed_send_is_retried_by_a_rerun_the_same_day():
    repo = InMemoryRepository([j120_in(3)])
    run(repo, 0, FakeNotifier(fail={"procurement_officer": 99}))
    fake = FakeNotifier()
    report = notify.notify_alerts(day(0), repo, fake, sleep=_no_wait)
    assert report.sent == 1 and actions(repo) == ["raised", "notify_failed", "notified"]


def test_an_adapter_crash_is_a_failure_not_an_exception():
    class Broken(FakeNotifier):
        def send(self, role, text):
            raise RuntimeError("boom with secrets")
    repo = InMemoryRepository([j120_in(3)])
    report = run(repo, 0, Broken())
    assert report.failed == 1
    assert get_alert_history(1, repo)[-1].note.endswith("(RuntimeError).")


def test_not_configured_is_skipped_with_one_log_line(caplog, monkeypatch):
    monkeypatch.setattr(notify, "_default_notifier", lambda: (None, ""))
    repo = InMemoryRepository([j120_in(3)])
    sync_alerts(day(0), repo)
    with caplog.at_level(logging.INFO, logger="modules.proc_contracts.notify"):
        report = notify.notify_alerts(day(0), repo)
    assert (report.configured, report.sent) == (False, 0)
    assert len([r for r in caplog.records if r.name == "modules.proc_contracts.notify"]) == 1
    assert actions(repo) == ["raised"]


def test_default_notifier_is_not_configured_in_the_suite():
    """conftest blanks TELEGRAM_*: the suite can never send a real message."""
    notifier, _ = notify._default_notifier()
    assert notifier is None


# ---- audit ------------------------------------------------------------------------------------
def test_sends_are_audited_under_their_own_action():
    repo = InMemoryRepository([j120_in(3)])
    run(repo, 0, FakeNotifier())
    run(repo, 4, FakeNotifier(fail={"director_general": 99}))
    got = {e.action for e in audit.list_events(module="proc_contracts", limit=1000)}
    assert {"proc_contracts.alert_message_sent", "proc_contracts.alert_message_failed"} <= got
    for e in audit.list_events(module="proc_contracts", limit=1000):
        audit.check_event(e)
        assert not e.action.endswith("notified")    # not a BF18 notification of a decision


# ---- test message --------------------------------------------------------------------------------
def test_notify_test_sends_one_message_marked_test():
    fake = FakeNotifier()
    r = notify.notify_test("director_general", fake, BASE, sleep=_no_wait)
    assert r.sent and len(fake.sent) == 1
    role, text = fake.sent[0]
    assert role == "director_general" and text.startswith("TEST · Rassed") and BASE + "/fr/rassed/alerts" in text


def test_notify_test_refusals(monkeypatch):
    assert notify.notify_test("auditor", FakeNotifier()).reason == "no_chat_for_role"
    monkeypatch.setattr(notify, "_default_notifier", lambda: (None, ""))
    assert notify.notify_test("director_general").reason == "not_configured"
