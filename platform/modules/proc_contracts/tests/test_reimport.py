"""Re-import keeps the step dates recorded by people (#65). Synthetic lots only."""
from datetime import date, timedelta

import pytest

from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import LifecycleEvent
from modules.proc_contracts.service import record_event, replace_all
from modules.proc_contracts.tests.helpers import AS_OF, d, lot


def day(k):
    return AS_OF + timedelta(days=k)


def excel():
    """What AFI's file holds: no evaluation report for lot 12, no signature for lot 10."""
    return [lot(12, "under_evaluation", opening=-98, sent_for_evaluation=-86),
            lot(10, "approved_waiting_signature", opening=-115, sent_for_evaluation=-107,
                evaluation_report=-70, commission_submission=-60, board_date=-50)]


def record(repo, lot_id, step, on, **kw):
    return record_event(LifecycleEvent(lot_id=lot_id, step=step, on=on, recorded_by="Responsable achats",
                                       confirmed=True, **kw), AS_OF, repo)


@pytest.fixture
def repo():
    return InMemoryRepository(excel())


def test_recorded_step_survives_a_reimport(repo):
    """#65 regression: before the fix the import put the file's lots back and lost the date."""
    record(repo, "12", "evaluation_report", day(-1))
    report = replace_all(excel(), [], repo, AS_OF)
    t12 = repo.lots["12"]
    assert t12.evaluation_report == d(-1) and t12.status == "evaluated"
    assert (report.tender_lots, report.reapplied_steps, report.conflicts, report.orphan_events) == (2, 1, [], [])
    assert len(repo.list_events("12")) == 1                        # the trace is untouched


def test_signature_recorded_keeps_the_lot_signed(repo):
    record(repo, "10", "signature_date", day(0))
    replace_all(excel(), [], repo, AS_OF)
    assert repo.lots["10"].status == "signed" and repo.lots["10"].days_left_to_j120 is None


def test_file_already_holding_the_date_changes_nothing(repo):
    record(repo, "12", "evaluation_report", day(-1))
    updated_file = [t.model_copy(update={"evaluation_report": d(-1), "status": "evaluated"}) if t.id == "12" else t
                    for t in excel()]
    report = replace_all(updated_file, [], repo, AS_OF)
    assert (report.reapplied_steps, report.conflicts) == (0, [])
    assert repo.lots["12"] == updated_file[0]


def test_file_with_another_date_keeps_the_recorded_one_and_reports_it(repo):
    record(repo, "12", "evaluation_report", day(-1))
    other = [t.model_copy(update={"evaluation_report": d(-5), "status": "evaluated"}) if t.id == "12" else t
             for t in excel()]
    report = replace_all(other, [], repo, AS_OF)
    assert repo.lots["12"].evaluation_report == d(-1)
    (c,) = report.conflicts
    assert (c.lot_id, c.step, c.imported, c.recorded) == ("12", "evaluation_report", day(-5), day(-1))


def test_latest_correction_wins(repo):
    record(repo, "12", "sent_for_evaluation", day(-80), correction=True, note="bordereau")
    record(repo, "12", "sent_for_evaluation", day(-82), correction=True, note="date exacte")
    replace_all(excel(), [], repo, AS_OF)
    assert repo.lots["12"].sent_for_evaluation == d(-82)
    assert repo.lots["12"].evaluation_days == 82


def test_recorded_opening_recomputes_j_milestones():
    repo = InMemoryRepository([lot(30, "not_launched", tuneps_insertion=-40)])
    record(repo, "30", "opening", day(-5))
    replace_all([lot(30, "not_launched", tuneps_insertion=-40)], [], repo, AS_OF)
    t = repo.lots["30"]
    assert t.status == "opened" and t.j120.date() == date(2027, 3, 23) and t.j60.date() == date(2027, 1, 22)


def test_lot_missing_from_the_file_is_reported_and_its_events_kept(repo):
    record(repo, "12", "evaluation_report", day(-1))
    report = replace_all([t for t in excel() if t.id != "12"], [], repo, AS_OF)
    assert report.orphan_events == ["12"] and "12" not in repo.lots
    assert len(repo.list_events("12")) == 1


def test_untouched_lots_keep_the_imported_values(repo):
    record(repo, "12", "evaluation_report", day(-1))
    replace_all(excel(), [], repo, AS_OF)
    assert repo.lots["10"] == excel()[1]


@pytest.mark.integration
def test_recorded_step_survives_a_reimport_on_postgres():
    from kernel import migrations
    from kernel.db import db_available
    from kernel.testing import guarded_engine, temporary_database
    from modules.proc_contracts.adapters.sql import SqlRepository

    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            sql = SqlRepository(engine)
            sql.replace_all(excel(), [])
            record(sql, "12", "evaluation_report", day(-1))
            report = replace_all(excel(), [], SqlRepository(engine), AS_OF)   # a later import, new adapter
            t12 = next(t for t in SqlRepository(engine).list_lots() if t.id == "12")
            assert t12.evaluation_report == d(-1) and t12.status == "evaluated"
            assert report.reapplied_steps == 1 and len(SqlRepository(engine).list_events("12")) == 1
        finally:
            engine.dispose()
