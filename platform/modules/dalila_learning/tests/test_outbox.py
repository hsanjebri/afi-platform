"""The audit outbox: builders and flush, against the memory store and a fake audit writer."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from modules.audit import contract as audit
from modules.dalila_learning import outbox
from modules.dalila_learning.contract import ConceptRef, NightReport, Synonym
from modules.dalila_learning.store import Decision, MemoryLearningStore

TUNIS = ZoneInfo("Africa/Tunis")
NOW = datetime(2026, 11, 29, 3, 15, tzinfo=TUNIS)
CONCEPT = ConceptRef(kind="zone", code=3)


def _syn(i: int = 1, term: str = "tounes", reason: str | None = None, status: str = "published") -> Synonym:
    return Synonym(id=i, term=term, concept=CONCEPT, status=status, reason=reason, conversations=6, dates=2,
                   consistency="6/6", run_date=date(2026, 11, 29))


class Trail:
    """A fake audit writer with dedupe by key, like the real one."""

    def __init__(self, fail: bool = False):
        self.entries: dict[str, audit.AuditEvent] = {}
        self.fail = fail

    def __call__(self, event):
        audit.check_event(event)
        if self.fail:
            raise RuntimeError("store down with secret text")
        self.entries.setdefault(event.dedupe_key, event)
        return event


def _store_with(*decisions: Decision) -> MemoryLearningStore:
    store = MemoryLearningStore()
    for d in decisions:
        store._add_decision(d)
    return store


def _all_decisions() -> list[Decision]:
    report = NightReport(run_date=date(2026, 11, 29), status="completed", published=1, rejected=1,
                         reasons={"label_collision": 1})
    return [outbox.published(_syn(1), NOW), outbox.rejected(_syn(2, "xyz", "label_collision", "rejected"), NOW),
            outbox.withdrawn(_syn(3, "abc"), "sami", NOW), outbox.night_run(report, NOW, "1/2", "2/3")]


def test_unaudited_decision_of_an_earlier_date_is_flushed():
    old = outbox.published(_syn(1), NOW - timedelta(days=9))
    store = _store_with(old)
    trail = Trail()
    assert outbox.flush(store, trail) == (1, 0)
    assert list(trail.entries) == ["dalila_learning:published:1"]
    assert trail.entries["dalila_learning:published:1"].at == NOW - timedelta(days=9)
    assert store.unaudited_decisions() == []


def test_flush_twice_writes_one_entry_per_decision():
    store = _store_with(*_all_decisions())
    trail = Trail()
    assert outbox.flush(store, trail) == (4, 0)
    assert outbox.flush(store, trail) == (0, 0)
    assert len(trail.entries) == 4


def test_audit_failure_leaves_decision_unaudited_and_later_flush_records_it():
    store = _store_with(*_all_decisions())
    failing = Trail(fail=True)
    assert outbox.flush(store, failing) == (0, 4)
    assert len(store.unaudited_decisions()) == 4
    trail = Trail()
    assert outbox.flush(store, trail) == (4, 0)
    assert store.unaudited_decisions() == []


def test_one_failure_does_not_stop_the_others_and_flush_never_raises():
    store = _store_with(*_all_decisions())
    trail = Trail()

    def flaky(event):
        if event.action == outbox.ACTION_REJECTED:
            raise RuntimeError("boom")
        return trail(event)

    assert outbox.flush(store, flaky) == (3, 1)
    assert [d.action for d in store.unaudited_decisions()] == [outbox.ACTION_REJECTED]


def test_flush_replays_in_id_order():
    store = _store_with(*_all_decisions())
    order = []
    outbox.flush(store, lambda e: order.append(e.action))
    assert order == [d.action for d in _all_decisions()]


def test_unreadable_outbox_returns_zero_without_raising():
    class Broken:
        def unaudited_decisions(self):
            raise RuntimeError("down")

    assert outbox.flush(Broken(), Trail()) == (0, 0)


@pytest.mark.parametrize("decision", _all_decisions(), ids=lambda d: d.action)
def test_builder_details_pass_audit_check(decision):
    event = outbox._event(decision)
    audit.check_event(event)
    assert not audit.requires_validation(decision.action)
    allowed = {"term", "concept", "conversations", "dates", "consistency", "reason", "baseline", "after",
               "status", "published", "rejected", "deferred", "purged"}
    assert set(decision.details) <= allowed


def test_builders_fields():
    pub, rej, wd, run = _all_decisions()
    assert (pub.action, pub.actor, pub.actor_kind, pub.dedupe_key) == (
        "dalila_learning.synonym.published", "dalila_learning.night", "system", "dalila_learning:published:1")
    assert (rej.action, rej.dedupe_key, rej.actor_kind) == (
        "dalila_learning.synonym.rejected", "dalila_learning:rejected:2", "system")
    assert (wd.action, wd.actor, wd.actor_kind, wd.dedupe_key) == (
        "dalila_learning.synonym.withdrawn", "sami", "user", "dalila_learning:withdrawn:3")
    assert (run.action, run.target, run.dedupe_key, run.actor_kind) == (
        "dalila_learning.night_run", "night_run:2026-11-29", "dalila_learning:night_run:2026-11-29", "system")
    assert run.details["baseline"] == "1/2" and run.details["after"] == "2/3"
    assert pub.details["concept"] == "zone:3"


def test_audit_target_is_the_synonym_id_and_rejected_term_is_not_in_the_trail():
    store = _store_with(*_all_decisions())
    trail = Trail()
    outbox.flush(store, trail)
    assert trail.entries["dalila_learning:published:1"].target == "synonym:1"
    assert trail.entries["dalila_learning:night_run:2026-11-29"].target == "night_run:2026-11-29"
    rejected = trail.entries["dalila_learning:rejected:2"]
    assert rejected.target == "synonym:2"
    assert "xyz" not in repr(rejected.model_dump())
    assert trail.entries["dalila_learning:published:1"].details["term"] == "tounes"


def test_no_conversation_reference_in_details():
    for decision in _all_decisions():
        assert "conversation_ref" not in decision.details
        assert "conversation" not in decision.details
