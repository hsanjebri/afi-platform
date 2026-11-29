"""Telegram text and triggers for integrity alerts (fake notifier, memory repo): synthetic values only."""
from datetime import timedelta

from modules.proc_contracts import notify
from modules.proc_contracts.adapters.fake_notifier import FakeNotifier
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.service import alerts_changed_on, list_stored_alerts, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.proc_contracts.tests.test_integrity_store import evidence, integrity

BASE = "https://rassed.example.test"
TITLE, NAME = "Acquisition de matériel fictif", "Société Fictive Alpha SARL"


def day(k: int):
    return AS_OF + timedelta(days=k)


def _no_wait(_s):
    pass


def notify_on(k: int, repo, fake):
    return notify.notify_alerts(day(k), repo, fake, BASE, sleep=_no_wait)


def stored(repo):
    return list_stored_alerts(repo=repo, family="integrity")[0]


def test_integrity_text_carries_no_amount_title_or_name():
    repo = InMemoryRepository([])
    ev = evidence(members=3)
    sync_alerts(day(0), repo, extra=[integrity(ev=ev, message=f"{TITLE} {NAME} 300000")])
    fake = FakeNotifier(roles=("procurement_officer", "director_general"))
    report = notify_on(0, repo, fake)
    assert report.sent == 1
    ((role, text),) = fake.sent
    assert role == "director_general"
    for forbidden in ("100000", "150000", "300000", TITLE, NAME, "tender-1", "to_confirm", "article_50"):
        assert forbidden not in text
    assert "pas une accusation" in text
    assert text.split("\n")[0] == "Rassed · Signal d'intégrité à examiner"
    assert "Plan, ligne 7 : fractionnement possible (seuil bas)" in text
    assert "Règle recommandation, à confirmer" in text
    assert f"{BASE}/fr/rassed/alerts/integrite" in text


def test_integrity_goes_to_director_general_only():
    repo = InMemoryRepository([])
    sync_alerts(day(0), repo, extra=[integrity(audience=["procurement_officer", "director_general"])])
    fake = FakeNotifier(roles=("procurement_officer", "director_general"))
    notify_on(0, repo, fake)
    assert [r for r, _ in fake.sent] == ["director_general"]


def test_one_message_on_raised_one_more_on_evidence_changed_none_on_rerun():
    repo = InMemoryRepository([])
    fake = FakeNotifier()
    sync_alerts(day(0), repo, extra=[integrity()])
    notify_on(0, repo, fake)
    notify_on(0, repo, fake)                                   # same-day rerun
    assert len(fake.sent) == 1 and "mis à jour" not in fake.sent[0][1]
    sync_alerts(day(1), repo, extra=[integrity(ev=evidence(members=3))])
    notify_on(1, repo, fake)
    notify_on(1, repo, fake)
    assert len(fake.sent) == 2
    assert fake.sent[1][1].split("\n")[0] == "Rassed · Signal d'intégrité à examiner (mis à jour)"
    sync_alerts(day(2), repo, extra=[integrity(ev=evidence(members=3))])   # unchanged evidence
    notify_on(2, repo, fake)
    assert len(fake.sent) == 2


def test_alerts_changed_on_returns_evidence_changed():
    repo = InMemoryRepository([])
    sync_alerts(day(0), repo, extra=[integrity()])
    sync_alerts(day(1), repo, extra=[integrity(ev=evidence(members=3))])
    (change,) = alerts_changed_on(day(1), repo, family="integrity")
    assert change.action == "evidence_changed"
    assert alerts_changed_on(day(1), repo) == []


def test_deadline_text_is_unchanged():
    repo = InMemoryRepository([lot(11, "under_evaluation", 2, opening=3 - 121, sent_for_evaluation=3 - 110)])
    sync_alerts(day(0), repo)
    (a,) = list_stored_alerts(repo=repo)
    expected = "\n".join([
        "Rassed · Rappel", "AO 11, lot 2 : J120, fin de validité des offres",
        f"Échéance : {day(3):%d/%m/%Y}, dans 3 jours", "Règle contractuelle", BASE + "/fr/rassed/alerts",
        "Information interne AFI : ce message ne décide rien."])
    assert notify.alert_text(a, BASE) == expected
    assert notify.alert_text(a, BASE, "raised") == expected


def test_integrity_text_is_exactly_the_whitelisted_string():
    repo = InMemoryRepository([])
    sync_alerts(day(0), repo, extra=[
        integrity(subject="consultation-1234", message=f"{TITLE} {NAME} 300000"),
        integrity(subject="11.2", n=11, lot_label="AO 11, lot 2", milestone="integrity_low_offer",
                  rule_id="integrity_abnormally_low_offer", message=f"{TITLE} {NAME} 300000")])
    by_lot = {s.lot_id: s for s in list_stored_alerts(repo=repo, family="integrity")}
    footer = "Information interne AFI : signal à examiner, pas une accusation ; ce message ne décide rien."
    link = f"{BASE}/fr/rassed/alerts/integrite"

    def expected(title, what, rule):
        return "\n".join([f"Rassed · {title}", what, rule, link, footer])

    plan_line = notify.alert_text(by_lot["consultation-1234"], BASE, "raised")
    assert plan_line == expected("Signal d'intégrité à examiner",
                                 "Plan, ligne 7 : fractionnement possible (seuil bas)", "Règle recommandation, à confirmer")
    tender = notify.alert_text(by_lot["11.2"], BASE, "raised")
    assert tender == expected("Signal d'intégrité à examiner", "AO 11, lot 2 : offre anormalement basse",
                              "Règle recommandation, à confirmer")
    changed = notify.alert_text(by_lot["11.2"], BASE, "evidence_changed")
    assert changed == expected("Signal d'intégrité à examiner (mis à jour)", "AO 11, lot 2 : offre anormalement basse",
                               "Règle recommandation, à confirmer")
