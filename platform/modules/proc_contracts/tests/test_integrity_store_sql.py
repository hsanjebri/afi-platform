"""Integrity alerts on PostgreSQL: migrated temporary database, synthetic values only."""
from datetime import timedelta

import pytest
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts.adapters.sql import SqlRepository
from modules.proc_contracts.service import acknowledge_alert, list_stored_alerts, sync_alerts
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.test_integrity_store import evidence, integrity

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

LONG_ID = "consultation-1234567890"       # 23 characters: did not fit lot_id String(16)


def day(k):
    return AS_OF + timedelta(days=k)


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def test_round_trip_keeps_family_evidence_long_lot_id_and_history(engine):
    repo = SqlRepository(engine)
    sync_alerts(day(0), repo, extra=[integrity(LONG_ID)])
    (row,) = list_stored_alerts(repo=repo, family="integrity")
    assert row.lot_id == LONG_ID and len(row.lot_id) == 23
    assert row.family == "integrity" and row.evidence == evidence()
    assert row.evidence.members[0].amount == "100000" and row.evidence.compared_value == "200000"
    assert list_stored_alerts(repo=repo) == []                          # default read: deadline only

    acknowledge_alert(row.id, "Responsable achats", None, repo)
    sync_alerts(day(1), repo, extra=[integrity(LONG_ID, ev=evidence(members=3))])
    back = SqlRepository(engine).get_alert(row.id)
    assert back.status == "new" and len(back.evidence.members) == 3
    assert [h.action for h in SqlRepository(engine).alert_history(row.id)] == [
        "raised", "acknowledged", "evidence_changed"]


def test_row_written_before_the_migration_reads_as_deadline(engine):
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO proc_contracts.alerts (alert_key, lot_id, n, milestone, level, due, days_left, rule_id, "
            "kind, rule_status, source, message, audience, flags, status, first_raised_at, last_seen_at) "
            "VALUES ('1:j120', '1', 1, 'j120', 'due', '2026-11-27', 2, 'j120', 'contractual', 'active', 's', 'm', "
            "'[]', '[]', 'new', now(), now())"))
    (row,) = SqlRepository(engine).list_stored_alerts()
    assert row.family == "deadline" and row.evidence is None
