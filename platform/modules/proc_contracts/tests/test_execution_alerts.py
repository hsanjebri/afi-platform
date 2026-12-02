"""Alerts for the deadlines of articles 101 to 104 on signed lots (in-memory store, invented data)."""
import os
from datetime import UTC, datetime
from types import SimpleNamespace

import yaml

from kernel.config import get_settings
from modules.proc_contracts import contract as contracts
from modules.proc_contracts import service
from modules.proc_contracts.contract import ExecutionEvent, LegalReference, StoredAlert
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.proc_contracts.tests.record_helpers import _e, acceptance, day, record, repo_with, signed_lot, statement
from modules.proc_rules import contract as rules

WORKS = "works_statement_acceptance"
POLICY = rules.alert_policy()


def ev(event: str, on: int, of=None, **kw) -> ExecutionEvent:
    return _e(ExecutionEvent, on, event=event, of_entry=of.id if of else None, **kw)


def setup(*, on: int = -5):
    """A signed lot with one interim statement dated `on` (due 8 days later)."""
    repo = repo_with(signed_lot())
    stmt = record(repo, statement(on))
    return repo, stmt


def exec_alerts(repo, as_of=AS_OF):
    return [a for a in service.list_alerts(as_of, repo=repo) if a.milestone in service.EXECUTION_MILESTONES]


def test_signed_lot_with_open_statement_gets_an_alert():
    repo, stmt = setup(on=-5)                       # due in 3 days
    (a,) = exec_alerts(repo)
    expected = rules.alert_level(day(3), AS_OF, policy=POLICY)
    assert a.level == expected.value == "reminder"
    assert (a.milestone, a.days_left, a.trigger_entry) == (WORKS, 3, stmt.id)
    assert a.rule_status == "to_confirm" and "to_confirm" in a.flags and a.legal_reference is None
    assert "art. 101" in a.message


def test_met_deadline_gives_no_alert():
    repo, stmt = setup(on=-5)
    record(repo, ev("statement_accepted", -1, stmt))
    assert exec_alerts(repo) == []


def test_overdue_deadline_escalates_like_other_deadlines():
    repo, _ = setup(on=-9)                          # due yesterday
    (a,) = exec_alerts(repo)
    assert a.level == rules.alert_level(day(-1), AS_OF, policy=POLICY).value == "overdue"
    assert a.audience == ["procurement_officer", "director_general"]
    far, _ = setup(on=-60)
    (b,) = exec_alerts(far)
    assert b.level == rules.alert_level(day(-52), AS_OF, policy=POLICY).value == "escalation"


def test_window_alerts_only_until_due():
    repo = repo_with(signed_lot())
    prov = record(repo, acceptance(-12, "provisional"))   # art. 102 window: 15 days -> due day 3
    window = lambda as_of: [a for a in exec_alerts(repo, as_of) if a.milestone == "payment_refusal_notice"]  # noqa: E731
    assert [a.level for a in window(AS_OF)] == ["reminder"]
    assert [a.level for a in window(day(3))] == ["due"]
    assert window(day(4)) == []                     # lapsed: no escalation
    record(repo, ev("payment_refused", -1, prov))
    assert window(AS_OF) == []


def test_two_statements_give_two_keys_and_old_keys_are_unchanged():
    repo = repo_with(signed_lot())
    s1, s2 = record(repo, statement(-5)), record(repo, statement(-4, number=2))
    alerts = exec_alerts(repo)
    keys = sorted(contracts.alert_key(a) for a in alerts)
    assert keys == [f"11:{WORKS}:e{s1.id}", f"11:{WORKS}:e{s2.id}"]
    assert all(contracts.alert_key(a) == service.alert_key(a) for a in alerts)
    j120 = service.lot_alerts(lot(1, "under_evaluation", opening=3 - 121), AS_OF, POLICY)
    assert [service.alert_key(a) for a in j120 if a.milestone == "j120"] == ["1:j120"]
    assert all(a.trigger_entry is None for a in j120)


def test_sync_raises_then_resolves_when_the_closing_event_is_recorded():
    repo, stmt = setup(on=-5)
    report = service.sync_alerts(AS_OF, repo)
    assert (report.raised, report.active) == (1, 1)
    (stored,) = repo.list_stored_alerts()
    assert stored.alert_key == f"11:{WORKS}:e{stmt.id}" and stored.status == "new"
    record(repo, ev("statement_accepted", 0, stmt), as_of=day(0))
    service.sync_alerts(day(1), repo)
    (after,) = repo.list_stored_alerts()
    assert after.status == "resolved"
    note = repo.alert_history(after.id)[-1].note
    assert note.startswith("Échéance") and "art. 101" in note and "Contrat signé" not in note


def test_list_alerts_includes_execution_alerts_and_keeps_order():
    repo = repo_with(signed_lot(), lot(7, "under_evaluation", opening=-121 + 3))   # J120 in 3 days
    record(repo, statement(-9))                     # overdue by one day
    alerts = service.list_alerts(AS_OF, repo=repo)
    ranks = [service.SEVERITY[a.level] for a in alerts]
    assert ranks == sorted(ranks) and ranks[0] == service.SEVERITY["overdue"]
    assert {a.milestone for a in alerts} >= {WORKS, "j120"}
    assert [a.milestone for a in service.list_alerts(AS_OF, levels=["overdue"], n=11, repo=repo)] == [WORKS]


def test_alert_message_has_no_amount():
    repo, _ = setup(on=-5)
    (a,) = exec_alerts(repo)
    assert "60000" not in a.message and "100000" not in a.message and "TND" not in a.message


def test_internal_rule_alert_waits_for_a_person_to_validate_it(tmp_path, monkeypatch):
    """A rule added to the file as internal is inert until a person validates it (#62): the file alone cannot
    invent an applicable deadline."""
    path = get_settings().rules_path
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["deadlines"].append({"id": "extra_delivery_rule", "kind": "internal", "source": "Règle inventée",
                              "trigger": "delivery", "days": 10, "status": "active"})
    copy = tmp_path / "rules.yaml"
    copy.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("RASSED_RULES_FILE", str(copy))
    get_settings.cache_clear()
    try:
        repo = repo_with(signed_lot())
        record(repo, ev("delivery", -7))
        alerts = service.list_alerts(AS_OF, repo=repo)
        assert [a for a in alerts if a.milestone == "extra_delivery_rule"] == []
    finally:
        monkeypatch.delenv("RASSED_RULES_FILE", raising=False)
        get_settings.cache_clear()


def stored_execution_alert(version="v1") -> StoredAlert:
    ref = LegalReference(rule_id=WORKS, due=day(3), kind="legal", rule_status="active", source="Art. 101",
                         article="101", version=version)
    return StoredAlert(
        alert_key=f"11:{WORKS}:e1", lot_id="11", n=11, milestone=WORKS, level="reminder", due=day(3), days_left=3,
        rule_id=WORKS, kind="legal", rule_status="active", source="Art. 101", message="AO 11 : x.",
        audience=["procurement_officer"], flags=["active"], legal_reference=ref, status="new",
        first_raised_at=datetime(2026, 1, 1, tzinfo=UTC), last_seen_at=datetime(2026, 1, 1, tzinfo=UTC))


def test_stored_execution_alert_keeps_a_confirmed_reference(monkeypatch):
    state = SimpleNamespace(status="active", reading=None, article="101", version="v1")
    monkeypatch.setattr(rules, "citation_state", lambda rule_id, cat=None: state)
    monkeypatch.setattr(rules, "effective_status", lambda rule_id, cat=None: "active")
    assert service._current_view(stored_execution_alert()).legal_reference is not None
    assert service._current_view(stored_execution_alert(version="v0")).legal_reference is None


def test_stored_j120_reference_still_needs_period_reading(monkeypatch):
    state = SimpleNamespace(status="active", reading=None, article="101", version="v1")
    monkeypatch.setattr(rules, "citation_state", lambda rule_id, cat=None: state)
    monkeypatch.setattr(rules, "effective_status", lambda rule_id, cat=None: "active")
    a = stored_execution_alert().model_copy(update={"milestone": "j120", "alert_key": "11:j120"})
    assert service._current_view(a).legal_reference is None


def test_lot_alerts_unchanged_for_tender_milestones():
    t = lot(1, "under_evaluation", opening=3 - 121)
    assert [a.milestone for a in service.lot_alerts(t, AS_OF, POLICY)] == ["j120"]
    assert service.execution_alerts(t, [], AS_OF, POLICY) == []


def _alert_with_catalogue_rule(tmp_path, monkeypatch, version):
    """One alert for an open works statement, the art. 101 rule read active from a catalogue copy (version or none)."""
    data = yaml.safe_load(get_settings().rules_path.read_text(encoding="utf-8"))
    rule = next(r for r in data["deadlines"] if r["id"] == WORKS)
    rule["status"] = "active"
    rule["citation"] = {"text": "decree", "article": "101", **({"version": version} if version else {})}
    copy = tmp_path / "rules.yaml"
    copy.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("RASSED_RULES_FILE", str(copy))
    get_settings.cache_clear()
    real = rules.rules_for_trigger

    def for_trigger(trigger, cat=None):
        # the confirmation store is not under test: read the copy's rule as confirmed
        return [r.model_copy(update={"status": "active", "article": "101", "version": version})
                if r.id == WORKS else r for r in real(trigger, cat)]

    monkeypatch.setattr(rules, "rules_for_trigger", for_trigger)
    try:
        repo, _ = setup(on=-5)
        (a,) = exec_alerts(repo)
        return a
    finally:
        monkeypatch.delenv("RASSED_RULES_FILE", raising=False)
        get_settings.cache_clear()


def test_active_versioned_rule_gives_an_alert_with_a_legal_reference(tmp_path, monkeypatch):
    a = _alert_with_catalogue_rule(tmp_path, monkeypatch, "v-test")
    assert a.rule_status == "active"
    assert (a.legal_reference.article, a.legal_reference.version) == ("101", "v-test")


def test_active_rule_without_version_gives_no_legal_reference(tmp_path, monkeypatch):
    a = _alert_with_catalogue_rule(tmp_path, monkeypatch, None)
    assert a.rule_status == "active" and a.legal_reference is None
