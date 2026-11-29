"""The decision log on PostgreSQL: round trip, append-only triggers, commit-order stamps under concurrency,
point-in-time reads and the not-migrated error, each on a temporary database through a guarded engine."""
import threading
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_rules import decisions
from modules.proc_rules.decisions import RuleDecision
from modules.proc_rules.decisions_sql import SqlDecisionStore

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

FP = "c" * 64


def decision(rule_id: str, action: str = "validate", **over) -> RuleDecision:
    base = dict(rule_id=rule_id, action=action, kind_pinned="internal", fingerprint=FP,
                decided_by="Personne Inventee", role="legal_admin", reason="Raison inventee")
    base.update(over)
    return RuleDecision(**base)


def unique_rule() -> str:
    return "rule_" + uuid.uuid4().hex[:12]


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def s(engine):
    return SqlDecisionStore(engine)


def test_round_trip_sets_id_and_commit_time(s):
    rid = unique_rule()
    first = s.append(decision(rid))
    assert first.decision_id is not None and first.effective_at is not None
    second = s.append(decision(rid, "deactivate"))
    assert second.decision_id > first.decision_id and second.effective_at > first.effective_at
    assert s.list(rid) == [first, second]
    assert s.list("rule_absent") == []


def test_caller_clock_is_ignored(s):
    from datetime import UTC, datetime
    rid = unique_rule()
    row = s.append(decision(rid, effective_at=datetime(2001, 1, 1, tzinfo=UTC)))
    assert row.effective_at.year >= 2026


def test_concurrent_appends_are_stamped_in_commit_order(s):
    rid = unique_rule()
    barrier = threading.Barrier(8)
    errors = []

    def work(i: int) -> None:
        try:
            barrier.wait()
            s.append(decision(rid, reason=f"raison {i}"))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    rows = s.list(rid)
    assert len(rows) == 8
    stamps = [r.effective_at for r in rows]  # listed by id: the stamps never go backwards, never tie
    assert stamps == sorted(stamps) and len(set(stamps)) == 8


def test_point_in_time_fold_reads_the_log_as_it_was(s):
    rid = unique_rule()
    a = s.append(decision(rid))
    b = s.append(decision(rid, "deactivate"))
    rows = s.list(rid)
    assert [r.decision_id for r in decisions.visible(rows, a.effective_at)] == [a.decision_id]
    assert [r.decision_id for r in decisions.visible(rows, b.effective_at)] == [a.decision_id, b.decision_id]
    assert decisions.visible(rows, a.effective_at.replace(year=2000)) == []


@pytest.mark.parametrize("statement", [
    "UPDATE proc_rules.rule_decisions SET decided_by = 'Autre Personne'",
    "DELETE FROM proc_rules.rule_decisions",
    "TRUNCATE proc_rules.rule_decisions",
])
def test_refuses_update_delete_truncate(s, engine, statement):
    rid = unique_rule()
    stored = s.append(decision(rid))
    with pytest.raises(DBAPIError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text(statement))
    assert s.list(rid) == [stored]


def test_refuses_an_unknown_action(engine):
    with pytest.raises(DBAPIError):
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO proc_rules.rule_decisions (rule_id, action, kind_pinned, fingerprint, decided_by, role,"
                " reason, effective_at) VALUES ('r', 'erase', 'internal', 'x', 'Aa Bb', 'legal_admin', 'r', now())"))


def test_not_migrated_raises_a_clear_error():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            with pytest.raises(RuntimeError, match="not migrated"):
                SqlDecisionStore(eng).list()
            with pytest.raises(RuntimeError, match="not migrated"):
                SqlDecisionStore(eng).append(decision(unique_rule()))
        finally:
            eng.dispose()
