"""Integrity family in the alert store (memory repo): synthetic values only, no model, no bus event."""
from datetime import timedelta

import pytest

from kernel.events import bus
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import Alert, AlertNotFound
from modules.proc_rules.contract import IntegrityEvidence, IntegrityMember
from modules.proc_contracts.service import (
    acknowledge_alert, alert_family, alerts_changed_on, get_alert_history, list_stored_alerts, sync_alerts,
)
from modules.proc_contracts.tests.helpers import AS_OF, lot

EVENTS = ("proc_contracts.alert_raised", "proc_contracts.alert_resolved", "proc_contracts.alert_acknowledged")


def day(k: int):
    return AS_OF + timedelta(days=k)


def member(n: int) -> IntegrityMember:
    return IntegrityMember(ref=f"tender-{n}", ref_kind="plan_line", n=n, amount="100000")


def evidence(members: int = 2, article: str | None = None) -> IntegrityEvidence:
    return IntegrityEvidence(
        signal="split_purchase", threshold_name="article_50_min", threshold_value="150000",
        compared_value=str(100000 * members), category="works", members=[member(i + 1) for i in range(members)],
        threshold_rule_id="article_50_thresholds", article=article, version="v1" if article else None,
        formula="somme des lignes comparée au seuil")


def integrity(subject: str = "consultation-1234", ev: IntegrityEvidence | None = None, **kw) -> Alert:
    base = dict(lot_id=subject, n=7, lot_label="Plan, ligne 7", milestone="integrity_split_min", due=day(0),
                days_left=0, level="reminder", rule_id="integrity_split_purchase", kind="recommendation",
                rule_status="to_confirm", source="proposition de l'équipe", audience=["director_general"],
                message="Signal à examiner.", flags=["to_confirm"], family="integrity", evidence=ev or evidence())
    return Alert(**base | kw)


def deadline_lot(days: int = 3, n: int = 1):
    return lot(n, "under_evaluation", opening=days - 121, sent_for_evaluation=days - 110)


@pytest.fixture
def seen():
    rows = []
    for name in EVENTS:
        bus.subscribe(name, rows.append)
    yield rows
    for name in EVENTS:
        bus.unsubscribe(name, rows.append)


def test_integrity_row_is_stored_resolved_and_seen_again():
    repo = InMemoryRepository([])
    report = sync_alerts(day(0), repo, extra=[integrity()])
    assert (report.raised, report.active, report.integrity_active) == (1, 0, 1)
    (row,) = repo.list_stored_alerts()
    assert row.family == "integrity" and row.alert_key == "consultation-1234:integrity_split_min"
    assert row.evidence == evidence() and row.lot_id == "consultation-1234"
    assert row.status == "new"

    gone = sync_alerts(day(1), repo)
    assert gone.resolved == 1
    row = repo.list_stored_alerts()[0]
    assert row.status == "resolved" and row.resolved_at is not None
    assert [h.note for h in repo.alert_history(row.id)][-1] == "Signal d'intégrité plus constaté : clos."

    again = sync_alerts(day(2), repo, extra=[integrity()])
    assert again.seen_again == 1
    assert repo.list_stored_alerts()[0].status == "new"
    assert [h.action for h in repo.alert_history(row.id)] == ["raised", "resolved", "seen_again"]


def test_integrity_row_can_be_acknowledged():
    repo = InMemoryRepository([])
    sync_alerts(day(0), repo, extra=[integrity()])
    (row,) = repo.list_stored_alerts()
    done = acknowledge_alert(row.id, "Responsable achats", "vu", repo)
    assert done.status == "acknowledged" and done.family == "integrity"
    assert [h.action for h in get_alert_history(row.id, repo)] == ["raised", "acknowledged"]


def test_default_reads_exclude_integrity():
    repo = InMemoryRepository([deadline_lot()])
    sync_alerts(day(0), repo, extra=[integrity()])
    assert [a.family for a in list_stored_alerts(repo=repo)] == ["deadline"]
    assert [a.family for a in list_stored_alerts(repo=repo, family="integrity")] == ["integrity"]
    assert [c.alert.family for c in alerts_changed_on(day(0), repo)] == ["deadline"]
    (change,) = alerts_changed_on(day(0), repo, family="integrity")
    assert change.alert.family == "integrity" and change.action == "raised"


def test_integrity_rows_publish_no_event(seen):
    repo = InMemoryRepository([])
    report = sync_alerts(day(0), repo, extra=[integrity()])
    (row,) = repo.list_stored_alerts()
    acknowledge_alert(row.id, "Responsable achats", None, repo)
    sync_alerts(day(1), repo)                                         # resolved
    seen_again = sync_alerts(day(2), repo, extra=[integrity()])       # seen again
    assert report.published == 0 and seen_again.published == 0
    assert seen == []
    # a deadline row still publishes
    sync_alerts(day(3), InMemoryRepository([deadline_lot()]))
    assert [e.name for e in seen] == ["proc_contracts.alert_raised"]


def test_changed_evidence_reopens_and_renotifies():
    repo = InMemoryRepository([])
    sync_alerts(day(0), repo, extra=[integrity()])
    (row,) = repo.list_stored_alerts()
    acknowledge_alert(row.id, "Responsable achats", None, repo)

    sync_alerts(day(1), repo, extra=[integrity(ev=evidence(members=3))])
    row = repo.list_stored_alerts()[0]
    assert row.status == "new" and len(row.evidence.members) == 3
    assert [h.action for h in repo.alert_history(row.id)] == ["raised", "acknowledged", "evidence_changed"]

    before = list(repo.history)
    sync_alerts(day(1), repo, extra=[integrity(ev=evidence(members=3))])   # same evidence: nothing written
    sync_alerts(day(2), repo, extra=[integrity(ev=evidence(members=3))])
    assert repo.history == before


def test_article_dropped_when_article_50_confirmation_is_void(monkeypatch):
    repo = InMemoryRepository([])
    sync_alerts(day(0), repo, extra=[integrity(ev=evidence(article="50"), rule_status="active", flags=[])])
    assert repo.list_stored_alerts()[0].evidence.article == "50"

    monkeypatch.setattr(service.rules, "effective_status", lambda rule_id: "active")
    kept = list_stored_alerts(repo=repo, family="integrity")[0]
    assert kept.evidence.article == "50" and kept.rule_status == "active"

    monkeypatch.setattr(service.rules, "effective_status", lambda rule_id: "to_confirm")
    view = list_stored_alerts(repo=repo, family="integrity")[0]
    assert view.evidence.article is None and view.evidence.version is None
    assert view.rule_status == "to_confirm" and "to_confirm" in view.flags
    assert repo.list_stored_alerts()[0].evidence.article == "50"      # nothing written

    def boom(rule_id):
        raise RuntimeError("catalogue unreadable")
    monkeypatch.setattr(service.rules, "effective_status", boom)
    view = list_stored_alerts(repo=repo, family="integrity")[0]
    assert view.evidence.article is None and view.rule_status == "to_confirm" and "to_confirm" in view.flags


def test_keep_integrity_leaves_integrity_rows_untouched():
    repo = InMemoryRepository([])
    sync_alerts(day(0), repo, extra=[integrity()])
    before_rows, before_history = repo.list_stored_alerts(), list(repo.history)
    report = sync_alerts(day(1), repo, keep_integrity=True)           # would resolve it otherwise
    assert repo.list_stored_alerts() == before_rows and repo.history == before_history
    assert report.resolved == 0
    sync_alerts(day(2), repo, extra=[integrity(ev=evidence(members=3))], keep_integrity=True)
    assert repo.list_stored_alerts() == before_rows and repo.history == before_history


def test_sync_without_extra_matches_deadline_only_run():
    a, b = InMemoryRepository([deadline_lot(3), deadline_lot(40, 2)]), InMemoryRepository([deadline_lot(3), deadline_lot(40, 2)])
    ra, rb = sync_alerts(day(0), a), sync_alerts(day(0), b, extra=(), keep_integrity=False)
    sync_alerts(day(1), a), sync_alerts(day(1), b)
    assert ra == rb and a.list_stored_alerts() == b.list_stored_alerts() and a.history == b.history
    assert all(r.family == "deadline" and r.evidence is None for r in a.list_stored_alerts())
    assert (ra.integrity_active, ra.integrity_error) == (0, None)


def test_alert_family():
    repo = InMemoryRepository([deadline_lot()])
    sync_alerts(day(0), repo, extra=[integrity()])
    families = {a.id: a.family for a in repo.list_stored_alerts()}
    assert {alert_family(i, repo) for i in families} == {"deadline", "integrity"}
    assert all(alert_family(i, repo) == f for i, f in families.items())
    with pytest.raises(AlertNotFound):
        alert_family(999, repo)
