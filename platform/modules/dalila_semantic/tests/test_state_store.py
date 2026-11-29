"""The concept-index state store on a migrated temporary database (synthetic values only)."""
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_semantic.adapters.sql import KNOWLEDGE_LOCK_KEY, SYNC_LOCK_KEY, SqlStateStore, knowledge_index
from modules.dalila_semantic.ports import IndexState, StateUnavailable

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

AT = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _state(version: str = "v1", ids: tuple[str, ...] = ("d3", "d1", "d2")) -> IndexState:
    return IndexState(version=version, document_ids=ids, concepts=2, documents=len(ids), synced_at=AT)


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


def test_empty_table_reads_none(engine):
    assert SqlStateStore(engine).read() is None


def test_write_then_read_round_trips(engine):
    store = SqlStateStore(engine)
    store.write(_state())
    assert store.read() == _state()
    assert store.read().document_ids == ("d3", "d1", "d2")


def test_second_write_replaces_the_first(engine):
    store = SqlStateStore(engine)
    store.write(_state("v1"))
    store.write(_state("v2", ("a",)))
    assert store.read() == _state("v2", ("a",))
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM dalila_semantic.concept_index")).scalar() == 1


def test_lock_is_exclusive(engine):
    first, second = SqlStateStore(engine), SqlStateStore(engine)
    with first.lock() as got_first:
        assert got_first is True
        with second.lock() as got_second:
            assert got_second is False
    with second.lock() as again:
        assert again is True


def test_broken_engine_raises_state_unavailable_without_sql():
    broken = sa.create_engine("postgresql+psycopg://nobody:nopass@127.0.0.1:1/none",
                              connect_args={"connect_timeout": 1})
    store = SqlStateStore(broken)
    for call in (store.read, lambda: store.write(_state())):
        with pytest.raises(StateUnavailable) as err:
            call()
        assert str(err.value) == "state_unavailable"
        assert "SELECT" not in str(err.value) and "INSERT" not in str(err.value)
    with pytest.raises(StateUnavailable):
        with store.lock():
            pass


def test_knowledge_state_isolated_from_concept_state(engine):
    concepts, knowledge = SqlStateStore(engine), SqlStateStore(engine, table=knowledge_index,
                                                               lock_key=KNOWLEDGE_LOCK_KEY)
    knowledge.write(_state("k1", ("knowledge/1",)))
    assert concepts.read() is None  # the concept table did not see the write
    concepts.write(_state("c1", ("c",)))
    assert knowledge.read() == _state("k1", ("knowledge/1",))
    assert concepts.read() == _state("c1", ("c",))
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM dalila_semantic.knowledge_index")).scalar() == 1
        assert conn.execute(sa.text("SELECT count(*) FROM dalila_semantic.concept_index")).scalar() == 1


def test_knowledge_lock_independent_of_concept_lock(engine):
    assert KNOWLEDGE_LOCK_KEY != SYNC_LOCK_KEY
    concepts = SqlStateStore(engine)
    knowledge, other = (SqlStateStore(engine, table=knowledge_index, lock_key=KNOWLEDGE_LOCK_KEY) for _ in range(2))
    with concepts.lock() as got_concepts:
        assert got_concepts is True
        with knowledge.lock() as got_knowledge:  # a running concept sync does not block a knowledge sync
            assert got_knowledge is True
            with other.lock() as second_knowledge:  # but two knowledge syncs exclude each other
                assert second_knowledge is False
