"""The import publishes one event with counts only, right after the commit and before the audit write."""
import pytest

from kernel.events import bus
from modules.audit import contract as audit
from modules.proc_importers.contract import import_afi
from modules.proc_importers.tests.test_import_audit import committed, _entries  # noqa: F401

NAME = "proc_importers.import_completed"


@pytest.fixture
def published():
    seen = []
    bus.subscribe(NAME, seen.append)
    yield seen
    bus.unsubscribe(NAME, seen.append)


def test_import_publishes_one_event_with_counts_only(committed, published):
    report = import_afi()
    assert len(published) == 1
    event = published[0]
    assert (event.name, event.source) == (NAME, "proc_importers")
    run_id = _entries()[0].details["run_id"]
    assert event.payload == {
        "run_id": run_id, "as_of": report.as_of.isoformat(), "regenerated_from_raw": False,
        "tender_lots": 21, "plan_items": 11, "reapplied_steps": 3, "conflicts": 2, "orphan_events": 1,
        "session_ref": None, "session_key_fp": None, "actor_kind": "system"}


def test_failed_import_publishes_nothing(committed, published):
    committed["report"] = RuntimeError("database down")
    with pytest.raises(RuntimeError):
        import_afi()
    assert published == []


def test_audit_failure_still_publishes_the_import(committed, published, monkeypatch):
    def boom(event):
        raise ConnectionError("store down")

    monkeypatch.setattr(audit, "record", boom)
    with pytest.raises(audit.AuditWriteFailed):
        import_afi()
    assert len(published) == 1


def test_event_is_published_before_the_audit_write(committed, monkeypatch):
    order = []
    real_publish, real_record = bus.publish, audit.record
    monkeypatch.setattr(bus, "publish", lambda e: (order.append("publish"), real_publish(e))[1])
    monkeypatch.setattr(audit, "record", lambda e: (order.append("record"), real_record(e))[1])
    import_afi()
    assert order == ["publish", "record"]
