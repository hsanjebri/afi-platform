"""The shared store cases against PostgreSQL on a migrated temporary database (synthetic values only)."""
import threading
from datetime import timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_learning.adapters.sql import SqlLearningStore
from modules.dalila_learning.contract import SCHEMA
from modules.dalila_learning.tests.store_cases import A, ALL_CASES, B, DAY, NOW, STALE, _decision, _new, _ref

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.mark.parametrize("case", ALL_CASES, ids=lambda case: case.__name__)
def test_sql_store(engine, case):
    case(SqlLearningStore(engine))


def test_two_engines_claiming_at_once_exactly_one_wins(engine):
    url = engine.url
    engines = [guarded_engine(url.render_as_string(hide_password=False)) for _ in range(2)]
    try:
        stores = [SqlLearningStore(e) for e in engines]
        barrier = threading.Barrier(2)
        results: list = [None, None]

        def attempt(i: int) -> None:
            barrier.wait()
            results[i] = stores[i].claim(DAY, NOW, STALE)

        threads = [threading.Thread(target=attempt, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        winners = [r for r in results if r is not None]
        assert len(winners) == 1
        with engine.connect() as conn:
            runs = conn.execute(sa.text(f'SELECT count(*) FROM "{SCHEMA}".runs')).scalar_one()
            lock = conn.execute(sa.text(f'SELECT run_id, token FROM "{SCHEMA}".night_lock')).one()
        assert runs == 1                                     # the loser leaves no run row
        assert (lock.run_id, lock.token) == (winners[0].run_id, winners[0].token)
    finally:
        for e in engines:
            e.dispose()


def test_takeover_waits_for_a_fenced_write_in_flight(engine):
    store = SqlLearningStore(engine)
    old = store.claim(DAY, NOW, STALE)
    with store._fenced(old):                                 # holds the share lock of the lock row
        takeover: list = []
        thread = threading.Thread(
            target=lambda: takeover.append(store.claim(DAY, NOW + STALE + timedelta(seconds=1), STALE)))
        thread.start()
        thread.join(timeout=0.5)
        assert thread.is_alive()                             # the takeover UPDATE is blocked by the share lock
    thread.join(timeout=10)
    assert takeover[0] is not None and takeover[0].token > old.token


def test_database_enforces_one_conversation_per_term(engine):
    store = SqlLearningStore(engine)
    assert store.add_evidence("sfa9s", A, _ref(1), NOW, DAY) is True
    with engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(sa.text(
            f'INSERT INTO "{SCHEMA}".evidence (term, kind, code, conversation_ref, observed_at, observed_on) '
            f"VALUES ('sfa9s', 'zone', 1, '{_ref(1)}', now(), current_date)"))


def test_database_allows_one_live_record_per_term(engine):
    store = SqlLearningStore(engine)
    claim = store.claim(DAY, NOW, STALE)
    store.stage(claim, [_new("sfa9s", A)], [], [_decision("sfa9s", "staged")], "1/1")
    with engine.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(sa.text(
            f'INSERT INTO "{SCHEMA}".synonyms (term, kind, code, status, conversations, dates, consistency, '
            f"run_date, run_id, token) VALUES ('sfa9s', 'zone', 1, 'staged', 5, 2, '1/1', current_date, 1, 1)"))
    assert store.live()["sfa9s"].concept == A and B not in store.live().values()
