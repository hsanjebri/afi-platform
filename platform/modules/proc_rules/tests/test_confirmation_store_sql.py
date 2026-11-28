"""Rule confirmations on PostgreSQL: round trip, idempotence (also concurrent), two people, append-only triggers,
and the not-migrated error, each on a temporary database through a guarded engine."""
import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_rules.adapters.confirmations_sql import SqlConfirmationStore
from modules.proc_rules.confirmations import RuleConfirmation

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

FP = "b" * 64
AT = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


def row(rule_id: str, **over) -> RuleConfirmation:
    base = dict(rule_id=rule_id, fingerprint=FP, text_id="texte-invente", article="12", version="v1",
                confirmed_by="Personne Inventee", confirmed_at=AT)
    base.update(over)
    return RuleConfirmation(**base)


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
    return SqlConfirmationStore(engine)


def test_sql_round_trip_and_idempotent(s):
    rid, other = unique_rule(), unique_rule()
    first = s.add(row(rid))
    assert first.id is not None
    assert first == row(rid).model_copy(update={"id": first.id})
    again = s.add(row(rid, confirmed_at=AT + timedelta(days=30)))
    assert again == first
    second = s.add(row(other))
    assert second.id > first.id
    assert s.list(rid) == [first]
    assert s.list() == [first, second]
    assert s.list("rule_absent") == []


def test_sql_concurrent_repeat_gives_one_row(s):
    rid = unique_rule()
    results, errors = [], []
    barrier = threading.Barrier(8)

    def work(i: int) -> None:
        try:
            barrier.wait()
            results.append(s.add(row(rid, confirmed_at=AT + timedelta(minutes=i))))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(results) == 8
    assert len({r.id for r in results}) == 1
    assert len({r.confirmed_at for r in results}) == 1
    assert len(s.list(rid)) == 1


def test_sql_two_people_give_two_rows(s):
    rid = unique_rule()
    a = s.add(row(rid, confirmed_by="Personne Un"))
    b = s.add(row(rid, confirmed_by="Personne Deux"))
    assert a.id != b.id
    assert [r.confirmed_by for r in s.list(rid)] == ["Personne Un", "Personne Deux"]


@pytest.mark.parametrize("statement", [
    "UPDATE proc_rules.rule_confirmations SET confirmed_by = 'Autre Personne'",
    "DELETE FROM proc_rules.rule_confirmations",
    "TRUNCATE proc_rules.rule_confirmations",
])
def test_sql_refuses_update_and_delete(s, engine, statement):
    rid = unique_rule()
    stored = s.add(row(rid))
    with pytest.raises(DBAPIError, match="append-only"):
        with engine.begin() as conn:
            conn.execute(text(statement))
    assert s.list(rid) == [stored]


def test_sql_not_migrated_raises_a_clear_error():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            with pytest.raises(RuntimeError, match="not migrated"):
                SqlConfirmationStore(eng).list()
            with pytest.raises(RuntimeError, match="not migrated"):
                SqlConfirmationStore(eng).add(row(unique_rule()))
        finally:
            eng.dispose()
