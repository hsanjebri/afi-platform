"""Integrity run wired into the daily sync (memory repo): invented lots, plan lines and thresholds only. The
thresholds are written to a temporary catalogue so a shipped value cannot decide a test. No model."""
from datetime import timedelta

import pytest
import yaml

from kernel.config import get_settings
from modules.proc_contracts import contract as contract_api
from modules.proc_contracts import integrity as integrity_module
from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import AlertNotFound, PlanItem
from modules.proc_contracts.service import alerts_changed_on, integrity_view, list_stored_alerts, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF, lot

INVENTED = {"works": {"min": 1000, "max": 5000}, "it_telecom_studies_and_supplies": {"min": 1000, "max": 5000},
            "other_supplies_and_services": {"min": 1000, "max": 5000}, "other_studies": {"min": 1000, "max": 5000}}
WORKS = "أشغال"                 # makes purchase_kind read "works"
SIMILAR = [f"{WORKS} alpha bravo charlie {i}" for i in (1, 2)]
RULES = ("integrity_split_purchase", "integrity_single_offer", "integrity_abnormally_low_offer")


@pytest.fixture(autouse=True)
def invented_thresholds(tmp_path, monkeypatch):
    data = yaml.safe_load(get_settings().rules_path.read_text(encoding="utf-8"))
    data["simplified_procedure_thresholds"]["categories"] = INVENTED
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("RASSED_RULES_FILE", str(path))
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


def day(k: int):
    return AS_OF + timedelta(days=k)


def deadline_lot(days: int = 3, n: int = 1):
    return lot(n, "under_evaluation", opening=days - 121, sent_for_evaluation=days - 110)


def plan_line(n: int, obj: str, kdt: float = 0.6) -> PlanItem:
    return PlanItem(id=f"consultation-{n}", n=n, kind="consultation", object=obj, estimated_cost_kdt=kdt,
                    planned={"launch": "2026-03"})


def repo_with_split(lots=None) -> InMemoryRepository:
    return InMemoryRepository(lots if lots is not None else [deadline_lot()],
                              [plan_line(i + 1, o) for i, o in enumerate(SIMILAR)])


def test_full_sync_stores_deadline_and_integrity_rows():
    repo = repo_with_split()
    report = sync_alerts(day(0), repo)
    assert report.integrity_error is None and report.integrity_active == 1 and report.active == 1
    rows = {s.family: s for s in repo.list_stored_alerts()}
    assert set(rows) == {"deadline", "integrity"}
    assert rows["integrity"].milestone == "integrity_split_min" and rows["integrity"].evidence is not None
    assert rows["integrity"].status == "new"
    assert report.published == 1                    # the deadline row only


def test_integrity_row_resolves_when_signal_is_gone():
    repo = repo_with_split()
    sync_alerts(day(0), repo)
    repo.plan = repo.plan[:1]
    report = sync_alerts(day(1), repo)
    (row,) = [s for s in repo.list_stored_alerts() if s.family == "integrity"]
    assert report.integrity_active == 0 and row.status == "resolved"


def test_inactive_integrity_rule_resolves_its_stored_rows_at_the_next_sync(tmp_path, monkeypatch):
    repo = repo_with_split()
    sync_alerts(day(0), repo)
    (row,) = [s for s in repo.list_stored_alerts() if s.family == "integrity"]
    assert row.status == "new"
    path = tmp_path / "rules.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for entry in data["integrity"]:
        entry["status"] = "inactive_until_afi_note"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    get_settings.cache_clear()
    report = sync_alerts(day(1), repo)
    (row,) = [s for s in repo.list_stored_alerts() if s.family == "integrity"]
    assert report.integrity_error is None and report.integrity_active == 0 and row.status == "resolved"
    assert repo.alert_history(row.id)[-1].note == "Signal d'intégrité plus constaté : clos."
    view = integrity_view(day(1), repo)
    assert {c.rule_id: c.not_evaluated for c in view.coverage}[RULES[0]] == {"rule_inactive": 2}


def test_split_anchor_change_resolves_the_old_row_and_raises_a_new_one():
    repo = repo_with_split()
    sync_alerts(day(0), repo)
    (old,) = [s for s in repo.list_stored_alerts() if s.family == "integrity"]
    assert old.lot_id == "consultation-1"
    repo.plan = [*repo.plan, PlanItem(id="consultation-3", n=3, kind="consultation", object=f"{WORKS} alpha bravo charlie 3",
                                      estimated_cost_kdt=0.6, planned={"launch": "2026-01"})]
    report = sync_alerts(day(1), repo)
    rows = {s.lot_id: s for s in repo.list_stored_alerts() if s.family == "integrity"}
    assert set(rows) == {"consultation-1", "consultation-3"}
    assert rows["consultation-1"].status == "resolved" and rows["consultation-3"].status == "new"
    assert repo.alert_history(rows["consultation-1"].id)[-1].note == "Signal d'intégrité plus constaté : clos."
    assert report.resolved == 1 and report.raised == 1 and report.integrity_active == 1


def test_integrity_failure_leaves_deadlines_and_integrity_rows_untouched(monkeypatch):
    repo = repo_with_split()
    sync_alerts(day(0), repo)
    before = next(s for s in repo.list_stored_alerts() if s.family == "integrity")
    history_before = list(repo.alert_history(before.id))

    def boom(as_of, repo):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(integrity_module, "integrity_run", boom)
    repo.lots = {t.id: t for t in [deadline_lot(days=-2)]}           # day 2: the deadline row moves to a new level
    report = sync_alerts(day(2), repo)

    assert report.integrity_error == "RuntimeError" and report.integrity_active == 0
    deadline = next(s for s in repo.list_stored_alerts() if s.family == "deadline")
    assert report.level_changed == 1 and deadline.level != "reminder" and deadline.last_seen_at.date() == day(2)
    after = next(s for s in repo.list_stored_alerts() if s.family == "integrity")
    assert after == before and after.status == "new" and after.last_seen_at == before.last_seen_at
    assert repo.alert_history(before.id) == history_before


def test_integrity_failure_drops_integrity_alerts_passed_in_extra(monkeypatch):
    repo = repo_with_split()
    run = integrity_module.integrity_run(AS_OF, repo)

    def boom(as_of, repo):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(integrity_module, "integrity_run", boom)
    report = sync_alerts(day(0), repo, extra=run.alerts)
    assert report.integrity_error == "RuntimeError"
    assert [s.family for s in repo.list_stored_alerts()] == ["deadline"]


def test_morning_briefing_inputs_unchanged_by_integrity_rows():
    with_integrity, deadline_only = repo_with_split(), InMemoryRepository([deadline_lot()])
    sync_alerts(day(0), with_integrity)
    sync_alerts(day(0), deadline_only)
    assert any(s.family == "integrity" for s in with_integrity.list_stored_alerts())

    def keys(changes):
        return [(c.alert.lot_id, c.alert.milestone, c.alert.level, c.action) for c in changes]

    assert keys(alerts_changed_on(day(0), with_integrity)) == keys(alerts_changed_on(day(0), deadline_only)) != []
    assert [a.alert_key for a in list_stored_alerts(repo=with_integrity)] == \
           [a.alert_key for a in list_stored_alerts(repo=deadline_only)]
    assert [c.alert.family for c in alerts_changed_on(day(0), with_integrity, family="integrity")] == ["integrity"]


def test_integrity_view_returns_rows_and_a_coverage_entry_per_rule():
    repo = repo_with_split()
    sync_alerts(day(0), repo)
    view = integrity_view(day(0), repo)
    assert view.as_of == day(0)
    assert [a.family for a in view.alerts] == ["integrity"]
    assert sorted(c.rule_id for c in view.coverage) == sorted(RULES)
    assert next(c for c in view.coverage if c.rule_id == RULES[0]).signals == 1


def test_integrity_view_lists_unresolved_first_then_recently_resolved_only():
    repo = repo_with_split()
    sync_alerts(day(0), repo)
    repo.plan = repo.plan[:1]
    sync_alerts(day(1), repo)                       # resolved on day 1
    assert [a.status for a in integrity_view(day(20), repo).alerts] == ["resolved"]
    assert integrity_view(day(40), repo).alerts == []
    repo.plan = [plan_line(i + 1, o) for i, o in enumerate(SIMILAR)]
    sync_alerts(day(41), repo)
    assert [a.status for a in integrity_view(day(41), repo).alerts] == ["new"]


def test_contract_wrappers_read_integrity_rows_and_family(monkeypatch):
    repo = repo_with_split()
    monkeypatch.setattr(service, "repository", lambda: repo)
    sync_alerts(day(0), repo)
    view = contract_api.integrity_alerts(day(0))
    assert len(view.alerts) == 1 and len(view.coverage) == 3
    by_family = {s.family: s.id for s in repo.list_stored_alerts()}
    assert contract_api.alert_family(by_family["integrity"]) == "integrity"
    assert contract_api.alert_family(by_family["deadline"]) == "deadline"
    with pytest.raises(AlertNotFound):
        contract_api.alert_family(9999)
