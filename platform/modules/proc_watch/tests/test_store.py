"""proc_watch store: the same behaviour on the memory and the SQL adapter (the SQL one on a migrated temporary
database through a guarded engine), plus the SQL-only guarantees: triggers, concurrency, one transaction per write."""
import threading
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Engine, Table, inspect, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DataError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_watch.adapters import sql
from modules.proc_watch.adapters.memory import MemoryWatchStore
from modules.proc_watch.adapters.sql import SqlWatchStore
from modules.proc_watch.contract import Actor, ItemNotFound, PortalEntry, RunReport, StoreRefused

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)
ADMIN = Actor(id="u-admin", name="Administrateur juridique")
OTHER = Actor(id="u-other", name="Autre administrateur")

needs_db = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


@pytest.fixture
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture(params=["memory", pytest.param("sql", marks=needs_db)])
def store(request):
    if request.param == "memory":
        return MemoryWatchStore()
    return SqlWatchStore(request.getfixturevalue("engine"))


@pytest.fixture
def sql_store(engine):
    return SqlWatchStore(engine)


def entry(n=1, **kw) -> PortalEntry:
    fields = {"link": f"https://portal.example.test/notice/{n}", "title": f"Avis fictif {n}",
              "reference": f"FICT-{n}", "published_on_text": "2026-11-20", "published_on": date(2026, 11, 20),
              "excerpt": "Texte fictif"}
    return PortalEntry(**{**fields, **kw})


def report(run_id, status="ok", **kw) -> RunReport:
    return RunReport(run_id=run_id, status=status, started_at=NOW, finished_at=LATER, **kw)


def test_same_key_twice_is_one_item(store):
    run = store.start_run(NOW)
    first, created = store.insert_item(entry(), run, NOW)
    second, created_again = store.insert_item(entry(title="Autre titre"), run, LATER)
    assert (created, created_again) == (True, False)
    assert second.id == first.id and second.title == "Avis fictif 1" and second.first_seen_at == NOW
    assert first.status == "pending" and first.changes == []
    assert len(store.list_items(None, 50)) == 1
    # also after a decision
    store.decide(first.id, "accepted", ADMIN, None, LATER)
    third, created_third = store.insert_item(entry(), run, LATER)
    assert created_third is False and third.status == "accepted"
    assert len(store.list_items(None, 50)) == 1


def test_changes_are_appended_and_latest_value_read(store):
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    assert store.latest_value(item.id, "reference") == "FICT-1"  # no change yet: the item's own value
    store.note_change(item.id, "reference", "FICT-1-bis", run, NOW)
    store.note_change(item.id, "reference", None, run, LATER)
    store.note_change(item.id, "title", "Nouveau titre", run, LATER)
    assert store.latest_value(item.id, "reference") is None  # the last note wins, even when it is empty
    assert store.latest_value(item.id, "title") == "Nouveau titre"
    assert store.latest_value(item.id, "published_on_text") == "2026-11-20"
    got = store.get_item(item.id)
    assert [(c.field, c.value) for c in got.changes] == [("reference", "FICT-1-bis"), ("reference", None),
                                                         ("title", "Nouveau titre")]
    assert got.title == "Avis fictif 1" and got.reference == "FICT-1"  # the item row itself is untouched
    with pytest.raises(ItemNotFound):
        store.note_change(9999, "title", "x", run, NOW)


def test_items_first_seen_in_run(store):
    run1, run2 = store.start_run(NOW), store.start_run(LATER)
    a, _ = store.insert_item(entry(1), run1, NOW)
    b, _ = store.insert_item(entry(2), run2, LATER)
    c, _ = store.insert_item(entry(3), run2, LATER)
    store.insert_item(entry(1), run2, LATER)  # already known: still first seen in run 1
    assert [i.id for i in store.items_first_seen_in(run1)] == [a.id]
    assert [i.id for i in store.items_first_seen_in(run2)] == [b.id, c.id]
    assert store.items_first_seen_in(999) == []


def test_listing_filters_and_counts(store):
    run = store.start_run(NOW)
    ids = [store.insert_item(entry(n), run, NOW)[0].id for n in (1, 2, 3)]
    store.decide(ids[0], "rejected", ADMIN, "hors sujet", LATER)
    assert [i.id for i in store.list_items(None, 50)] == ids[::-1]
    assert [i.id for i in store.list_items("pending", 50)] == [ids[2], ids[1]]
    assert [i.id for i in store.list_items("rejected", 50)] == [ids[0]]
    assert len(store.list_items(None, 2)) == 2
    assert store.count_pending() == 2
    assert store.get_item(ids[0]).decision_note == "hors sujet"
    assert store.get_item(9999) is None


def test_decide_records_who_and_when(store):
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    decided = store.decide(item.id, "accepted", ADMIN, "ok", LATER)
    assert (decided.status, decided.decided_by_id, decided.decided_by, decided.decided_at, decided.decision_note) == \
        ("accepted", "u-admin", ADMIN.name, LATER, "ok")
    assert store.decide(9999, "accepted", ADMIN, None, LATER) is None


def test_decided_item_is_immutable(store):
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    assert store.decide(item.id, "accepted", ADMIN, "ok", LATER) is not None
    assert store.decide(item.id, "rejected", OTHER, "non", LATER) is None  # a conflict: the first decision stands
    assert store.decide(item.id, "accepted", OTHER, "encore", LATER) is None
    kept = store.get_item(item.id)
    assert (kept.status, kept.decided_by_id, kept.decision_note) == ("accepted", "u-admin", "ok")
    with pytest.raises(StoreRefused):
        store.raw_update(item.id, decision_note="réécrit")
    with pytest.raises(StoreRefused):
        store.raw_update(item.id, status="pending")
    store.note_change(item.id, "title", "Titre revu", run, LATER)  # a change note can still be appended
    assert store.get_item(item.id).changes[0].value == "Titre revu"


def test_pending_item_data_fields_are_immutable(store):
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    for field, value in [("title", "Autre"), ("reference", "X"), ("published_on_text", "2026-01-01"),
                         ("published_on", date(2026, 1, 1)), ("excerpt", "Autre"),
                         ("link", "https://portal.example.test/other"), ("first_seen_at", LATER), ("run_id", 99)]:
        with pytest.raises(StoreRefused):
            store.raw_update(item.id, **{field: value})
    assert store.get_item(item.id) == item


def test_run_lock_is_exclusive(store):
    with store.run_lock() as first:
        assert first is True
        with store.run_lock() as second:
            assert second is False
        with store.run_lock() as third:  # a refused attempt must not release the holder's lock
            assert third is False
    with store.run_lock() as again:
        assert again is True


def test_finish_run_only_from_running(store):
    assert store.last_run() is None and store.last_finished_run() is None
    run = store.start_run(NOW)
    assert store.last_run().status == "running" and store.last_finished_run() is None
    store.finish_run(run, report(run, items_new=2, rows_seen=5, failures={"EntryLinkRefused": 1}))
    done = store.last_finished_run()
    assert (done.run_id, done.status, done.items_new, done.rows_seen, done.finished_at, done.failures) == \
        (run, "ok", 2, 5, LATER, {"EntryLinkRefused": 1})
    with pytest.raises(StoreRefused):
        store.finish_run(run, report(run, "failed"))
    with pytest.raises(StoreRefused):
        store.finish_run(999, report(999))
    assert store.last_run().status == "ok"
    second = store.start_run(LATER)
    assert store.last_run().run_id == second and store.last_finished_run().run_id == run


def test_items_are_never_deleted(store):
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    with pytest.raises(StoreRefused):
        store.raw_delete(item.id)
    assert store.get_item(item.id) is not None


# ---- SQL only -----------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
class TestSql:
    def test_rows_refuse_delete_and_truncate(self, sql_store, engine):
        run = sql_store.start_run(NOW)
        item, _ = sql_store.insert_item(entry(), run, NOW)
        sql_store.note_change(item.id, "title", "Titre revu", run, NOW)
        sql_store.finish_run(run, report(run))
        statements = [
            "DELETE FROM proc_watch.items", "TRUNCATE proc_watch.items CASCADE",
            "DELETE FROM proc_watch.item_changes", "TRUNCATE proc_watch.item_changes",
            "UPDATE proc_watch.item_changes SET value = 'x'",
            "DELETE FROM proc_watch.runs", "TRUNCATE proc_watch.runs CASCADE",
            "UPDATE proc_watch.runs SET status = 'failed'",
        ]
        for statement in statements:
            with pytest.raises(Exception) as refused, engine.begin() as conn:
                conn.execute(text(statement))
            assert "InsufficientPrivilege" in type(refused.value.orig).__name__, statement
        with engine.connect() as conn:
            counts = [conn.execute(text(f"SELECT count(*) FROM proc_watch.{t}")).scalar_one()
                      for t in ("items", "item_changes", "runs")]
        assert counts == [1, 1, 1]

    def test_concurrent_same_link_is_one_item(self, sql_store):
        run = sql_store.start_run(NOW)
        barrier = threading.Barrier(8)
        results, errors = [], []

        def worker():
            try:
                barrier.wait(timeout=10)
                results.append(sql_store.insert_item(entry(), run, NOW))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        [t.start() for t in threads]
        [t.join(timeout=30) for t in threads]
        assert errors == []
        assert sorted(created for _, created in results) == [False] * 7 + [True]
        assert len({item.id for item, _ in results}) == 1
        assert len(sql_store.list_items(None, 50)) == 1

    def test_concurrent_decisions_one_wins(self, sql_store):
        run = sql_store.start_run(NOW)
        item, _ = sql_store.insert_item(entry(), run, NOW)
        barrier = threading.Barrier(2)
        results = {}

        def decide(name, decision, actor):
            barrier.wait(timeout=10)
            results[name] = sql_store.decide(item.id, decision, actor, name, LATER)

        threads = [threading.Thread(target=decide, args=("a", "accepted", ADMIN)),
                   threading.Thread(target=decide, args=("b", "rejected", OTHER))]
        [t.start() for t in threads]
        [t.join(timeout=30) for t in threads]
        winners = [k for k, v in results.items() if v is not None]
        assert len(winners) == 1
        kept = sql_store.get_item(item.id)
        assert kept.decision_note == winners[0] and kept.status == results[winners[0]].status

    def test_failed_insert_leaves_other_items_intact(self, sql_store):
        run = sql_store.start_run(NOW)
        first, _ = sql_store.insert_item(entry(1), run, NOW)
        bad = entry(2, title="Avis \x00 fictif")
        with pytest.raises(DataError):
            sql_store.insert_item(bad, run, NOW)
        last, _ = sql_store.insert_item(entry(3), run, NOW)
        assert [i.id for i in sql_store.items_first_seen_in(run)] == [first.id, last.id]

    def test_run_lock_is_held_by_another_connection_and_released(self, sql_store):
        results = []
        with sql_store.run_lock() as mine:
            thread = threading.Thread(target=lambda: results.append(_try_lock(sql_store)))
            thread.start()
            thread.join(timeout=30)
        assert mine is True and results == [False]
        assert _try_lock(sql_store) is True  # released when the block ends

    def test_migration_matches_adapter_tables(self, engine):
        for table in sql.metadata.tables.values():
            assert table_differences(engine, table) == []

    def test_unmigrated_schema_is_named(self):
        with temporary_database() as url:
            eng = guarded_engine(url)
            try:
                with pytest.raises(RuntimeError, match="not migrated"):
                    SqlWatchStore(eng).count_pending()
            finally:
                eng.dispose()


def _try_lock(sql_store) -> bool:
    with sql_store.run_lock() as got:
        return got


def _type(column_type) -> str:
    return str(column_type.compile(dialect=postgresql.dialect()))


def table_differences(engine: Engine, table: Table) -> list[str]:
    insp = inspect(engine)
    if not insp.has_table(table.name, schema=table.schema):
        return [f"{table.name}: missing in database"]
    out = []
    reflected = {c["name"]: c for c in insp.get_columns(table.name, schema=table.schema)}
    declared = {c.name: c for c in table.columns}
    out += [f"{table.name}.{n}: one side only" for n in sorted(reflected.keys() ^ declared.keys())]
    for name in sorted(reflected.keys() & declared.keys()):
        if _type(reflected[name]["type"]) != _type(declared[name].type):
            out.append(f"{table.name}.{name}: type differs")
        if reflected[name]["nullable"] != declared[name].nullable:
            out.append(f"{table.name}.{name}: nullability differs")
    pk = insp.get_pk_constraint(table.name, schema=table.schema)["constrained_columns"]
    if set(pk) != {c.name for c in table.primary_key.columns}:
        out.append(f"{table.name}: primary key differs")
    return out
