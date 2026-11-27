"""The import writes one audit entry, keyed by what was committed (no database needed)."""
import logging

import pytest

from modules.audit import contract as audit
from modules.proc_contracts import contract as contracts
from modules.proc_importers import service
from modules.proc_importers.contract import import_afi

MARKER = "MARKER-5d10"


def _report(conflicts: int = 2, orphans: int = 1) -> contracts.ReplaceReport:
    return contracts.ReplaceReport(
        tender_lots=21, plan_items=11, reapplied_steps=3,
        conflicts=[contracts.StepConflict(lot_id=f"9{i}", step="opening", imported="2026-01-05",
                                          recorded="2026-01-07") for i in range(conflicts)],
        orphan_events=[f"8{i}" for i in range(orphans)])


@pytest.fixture
def committed(monkeypatch):
    """Patch the proc_contracts contract: the read-back returns the lots and plan the test sets."""
    state = {"report": _report(), "lots": None, "plan": None, "calls": 0}
    real_lots, real_plan = service.read_clean(service.get_settings().clean_dir)
    state["lots"], state["plan"] = real_lots, real_plan

    def replace_all(lots, plan):
        state["calls"] += 1
        if isinstance(state["report"], Exception):
            raise state["report"]
        return state["report"]

    monkeypatch.setattr(contracts, "replace_all", replace_all)
    monkeypatch.setattr(contracts, "list_tenders", lambda status=None: list(state["lots"]))
    monkeypatch.setattr(contracts, "list_plan", lambda: list(state["plan"]))
    return state


def _entries():
    return audit.list_events(module="proc_importers")


def test_import_writes_one_entry_with_counts_only(committed):
    report = import_afi()
    entries = _entries()
    assert len(entries) == 1
    e = entries[0]
    assert (e.action, e.actor, e.actor_kind, e.module) == ("proc_importers.import_run", "system", "system",
                                                          "proc_importers")
    run_id = e.details["run_id"]
    assert len(run_id) == 32
    assert e.dedupe_key == f"proc_importers.import_run:{run_id}"
    assert e.target == f"import:{report.as_of.isoformat()}:{run_id[:12]}"
    assert [(s.kind, s.ref) for s in e.sources] == [("document", "tenders_2026.json"),
                                                   ("document", "plan_2026.json")]
    assert e.calculation is None and e.validation is None
    assert e.details == {"run_id": run_id, "regenerated_from_raw": False, "tender_lots": 21, "plan_items": 11,
                         "reapplied_steps": 3, "conflicts": 2, "orphan_events": 1}
    text = e.model_dump_json()
    for lot in committed["lots"]:
        assert f'"{lot.id}"' not in text.replace(run_id, "")
    assert "91" not in e.details.values() and "80" not in e.details.values()


def test_failed_import_writes_nothing(committed):
    committed["report"] = RuntimeError("database down")
    with pytest.raises(RuntimeError):
        import_afi()
    assert _entries() == []


def test_failed_import_audit_is_closed_by_rerun_without_duplicate(committed, monkeypatch):
    real = audit.record
    calls = {"n": 0}

    def flaky(event):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("store down")
        return real(event)

    monkeypatch.setattr(audit, "record", flaky)
    with pytest.raises(audit.AuditWriteFailed):
        import_afi()
    assert _entries() == []
    import_afi()
    assert len(_entries()) == 1
    import_afi()
    assert len(_entries()) == 1


def test_different_result_gives_a_different_run(committed):
    import_afi()
    committed["report"] = _report(conflicts=0, orphans=0)
    import_afi()
    entries = _entries()
    assert len(entries) == 2
    assert entries[0].details["run_id"] != entries[1].details["run_id"]


def test_same_day_imports_with_different_recorded_commission_file_date_give_two_entries(committed):
    import_afi()
    lots = list(committed["lots"])
    lots[0] = lots[0].model_copy(update={"commission_file_complete": None if lots[0].commission_file_complete
                                         else __import__("datetime").datetime(2026, 11, 20)})
    committed["lots"] = lots
    import_afi()
    entries = _entries()
    assert len(entries) == 2
    assert {e.target.split(":")[1] for e in entries} == {entries[0].target.split(":")[1]}
    assert entries[0].details["run_id"] != entries[1].details["run_id"]


def test_audit_failure_log_carries_no_exception_text(committed, monkeypatch, caplog):
    def boom(event):
        raise ConnectionError(f"{MARKER} secret statement parameters")

    monkeypatch.setattr(audit, "record", boom)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(audit.AuditWriteFailed) as info:
            import_afi()
    assert MARKER not in caplog.text
    assert MARKER not in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__
    assert info.value.error_type == "ConnectionError"
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1 and warnings[0].exc_info is None
    assert "action=proc_importers.import_run" in caplog.text and "error=ConnectionError" in caplog.text


def test_audit_rejected_passes_through_the_writer(committed, monkeypatch):
    def rejected(event):
        raise audit.AuditRejected("x")

    monkeypatch.setattr(audit, "record", rejected)
    with pytest.raises(audit.AuditRejected) as info:
        import_afi()
    assert not isinstance(info.value, audit.AuditWriteFailed)
