"""proc_watch store: the same behaviour on the memory and the SQL adapter (the SQL one on a migrated temporary
database through a guarded engine), plus the SQL-only guarantees: triggers, concurrency, one transaction per write."""
import threading
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Engine, Table, inspect, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DataError, DBAPIError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_watch.adapters import sql
from modules.proc_watch.adapters.memory import MemoryWatchStore
from modules.proc_watch.adapters.sql import SqlWatchStore
from modules.proc_watch.contract import (
    Actor, ItemNotFound, ItemSummary, PortalEntry, RunReport, StoreRefused, SUMMARY_LABEL_AR, SUMMARY_LABEL_FR,
)
from modules.proc_watch.store import WatchStore

NOW = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)
ADMIN = Actor(id="u-admin", name="Administrateur juridique")
OTHER = Actor(id="u-other", name="Autre administrateur")

needs_db = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]


# Raw statements the triggers refuse (all with SQLSTATE 42501), with the trigger's message and the triggers
# that produce the refusal (a cascading TRUNCATE reaches the tables that reference the first one).
_ITEMS_TRUNCATE = [("items_no_truncate", "items"), ("item_changes_no_truncate", "item_changes"),
                   ("summaries_no_truncate", "summaries")]
_ALL_TRUNCATE = [("runs_no_truncate", "runs"), *_ITEMS_TRUNCATE]
_CHANGES = ("item_changes_immutable", "item_changes")
REFUSED = [
    ("DELETE FROM proc_watch.items WHERE id = :decided", "proc_watch.items refuses DELETE"),
    ("TRUNCATE proc_watch.items CASCADE", "proc_watch.items refuses TRUNCATE"),
    ("UPDATE proc_watch.items SET decision_note = 'réécrit' WHERE id = :decided",
     "proc_watch.items: a decided item is immutable"),
    ("UPDATE proc_watch.items SET status = 'rejected' WHERE id = :decided",
     "proc_watch.items: a decided item is immutable"),
    ("DELETE FROM proc_watch.item_changes", "proc_watch.item_changes refuses DELETE"),
    ("TRUNCATE proc_watch.item_changes", "proc_watch.item_changes refuses TRUNCATE"),
    ("UPDATE proc_watch.item_changes SET value = 'x'", "proc_watch.item_changes refuses UPDATE"),
    ("DELETE FROM proc_watch.summaries", "proc_watch.summaries refuses DELETE"),
    ("UPDATE proc_watch.summaries SET text = 'réécrit'", "proc_watch.summaries refuses UPDATE"),
    ("TRUNCATE proc_watch.summaries", "proc_watch.summaries refuses TRUNCATE"),
    ("DELETE FROM proc_watch.runs", "proc_watch.runs refuses DELETE"),
    ("TRUNCATE proc_watch.runs CASCADE", "proc_watch.runs refuses TRUNCATE"),
    ("UPDATE proc_watch.runs SET status = 'failed'", "proc_watch.runs: a finished run is immutable"),
]
TRIGGERS = {
    REFUSED[0][0]: [("items_no_delete", "items")],
    REFUSED[1][0]: _ITEMS_TRUNCATE,
    REFUSED[2][0]: [("items_update_guard", "items")],
    REFUSED[3][0]: [("items_update_guard", "items")],
    REFUSED[4][0]: [_CHANGES],
    REFUSED[5][0]: [("item_changes_no_truncate", "item_changes")],
    REFUSED[6][0]: [_CHANGES],
    REFUSED[7][0]: [("summaries_immutable", "summaries")],
    REFUSED[8][0]: [("summaries_immutable", "summaries")],
    REFUSED[9][0]: [("summaries_no_truncate", "summaries")],
    REFUSED[10][0]: [("runs_no_delete", "runs")],
    REFUSED[11][0]: _ALL_TRUNCATE,
    REFUSED[12][0]: [("runs_update_guard", "runs")],
}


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
    store.note_change(item.id, "title", "Titre revu", run, LATER)  # a change note can still be appended
    assert store.get_item(item.id).changes[0].value == "Titre revu"


def test_summary_is_write_once(store):
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    assert store.insert_summary(item.id, "Premier résumé.", NOW) is True
    assert store.insert_summary(item.id, "Second résumé.", LATER) is False
    kept = store.get_item(item.id).summary
    assert (kept.text, kept.created_at) == ("Premier résumé.", NOW)


def test_summary_appears_on_every_item_read(store):
    run = store.start_run(NOW)
    with_summary, _ = store.insert_item(entry(1), run, NOW)
    without, _ = store.insert_item(entry(2), run, NOW)
    assert with_summary.summary is None  # nothing stored yet
    store.insert_summary(with_summary.id, "Résumé.", NOW)
    expected = ItemSummary(text="Résumé.", created_at=NOW)
    assert store.get_item(with_summary.id).summary == expected
    assert store.get_item(without.id).summary is None
    listed = {i.id: i.summary for i in store.list_items(None, 10)}
    assert listed == {with_summary.id: expected, without.id: None}
    assert {i.id: i.summary for i in store.items_first_seen_in(run)} == listed
    again, created = store.insert_item(entry(1), run, LATER)  # a known link read back through insert_item
    assert (created, again.summary) == (False, expected)
    decided = store.decide(with_summary.id, "accepted", ADMIN, "ok", LATER)
    assert decided.summary == expected  # a decision keeps the summary
    assert store.get_item(with_summary.id).summary == expected
    label = store.get_item(with_summary.id).summary
    assert (label.generated, label.review, label.label_fr, label.label_ar) == \
        (True, "à valider", SUMMARY_LABEL_FR, SUMMARY_LABEL_AR)


def test_summary_leaves_item_fields_unchanged(store):
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    store.note_change(item.id, "title", "Titre revu", run, NOW)
    before = store.get_item(item.id)
    store.insert_summary(item.id, "Résumé.", LATER)
    after = store.get_item(item.id)
    assert after.model_copy(update={"summary": None}) == before
    assert after.summary is not None
    assert store.latest_value(item.id, "title") == "Titre revu"


def test_summary_for_unknown_item_is_refused(store):
    with pytest.raises(StoreRefused):
        store.insert_summary(9999, "Résumé.", NOW)


@pytest.mark.parametrize("text", ["", "x" * 601])
def test_summary_text_outside_one_to_600_characters_is_refused(store, text):
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    with pytest.raises(StoreRefused):
        store.insert_summary(item.id, text, NOW)
    assert store.get_item(item.id).summary is None
    assert store.insert_summary(item.id, "x" * 600, NOW) is True


def test_run_report_keeps_summary_counters(store):
    run = store.start_run(NOW)
    assert store.last_run().summaries_kept == 0
    store.finish_run(run, report(run, items_new=10, summaries_kept=4, summaries_refused=3,
                                 summaries_unavailable=2, summaries_skipped=1))
    done = store.last_finished_run()
    assert (done.summaries_kept, done.summaries_refused, done.summaries_unavailable, done.summaries_skipped) == \
        (4, 3, 2, 1)
    assert store.last_run() == done


def test_negative_summary_counter_is_refused():
    with pytest.raises(ValueError):
        RunReport(status="ok", started_at=NOW, summaries_kept=-1)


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


@pytest.mark.parametrize("cls", [MemoryWatchStore, SqlWatchStore])
def test_store_exposes_no_way_to_update_or_delete_an_item(cls):
    public = {name for name in dir(cls) if not name.startswith("_") and callable(getattr(cls, name))}
    assert public == set(WatchStore.__protocol_attrs__)
    assert not {n for n in public if n.startswith(("raw", "update", "delete", "remove", "truncate", "purge"))}


def test_memory_store_hands_out_copies():
    store = MemoryWatchStore()
    run = store.start_run(NOW)
    item, _ = store.insert_item(entry(), run, NOW)
    store.note_change(item.id, "title", "Titre revu", run, NOW)
    store.decide(item.id, "accepted", ADMIN, "ok", LATER)
    for got in (store.get_item(item.id), store.list_items(None, 50)[0], store.items_first_seen_in(run)[0]):
        got.title = "Modifié"
        got.status = "pending"
        got.decision_note = "réécrit"
        got.changes.append(got.changes[0].model_copy(update={"value": "ajouté"}))
        got.changes[0].value = "réécrit"
    kept = store.get_item(item.id)
    assert (kept.title, kept.status, kept.decision_note) == ("Avis fictif 1", "accepted", "ok")
    assert [c.value for c in kept.changes] == ["Titre revu"]
    assert store.count_pending() == 0


# ---- SQL only -----------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
class TestSql:
    def _seed(self, sql_store):
        """One run, one pending item with a change and a summary, plus a decided item and a finished run."""
        run = sql_store.start_run(NOW)
        item, _ = sql_store.insert_item(entry(1), run, NOW)
        decided, _ = sql_store.insert_item(entry(2), run, NOW)
        sql_store.note_change(item.id, "title", "Titre revu", run, NOW)
        sql_store.insert_summary(item.id, "Résumé.", NOW)
        sql_store.decide(decided.id, "accepted", ADMIN, "ok", LATER)
        sql_store.finish_run(run, report(run))
        return item.id, decided.id

    def _counts(self, engine):
        with engine.connect() as conn:
            return [conn.execute(text(f"SELECT count(*) FROM proc_watch.{t}")).scalar_one()
                    for t in ("items", "item_changes", "runs")]

    @pytest.mark.parametrize("statement, message", REFUSED)
    def test_triggers_refuse_raw_statements(self, sql_store, engine, statement, message):
        item_id, decided_id = self._seed(sql_store)
        before = self._counts(engine)
        with pytest.raises(DBAPIError) as refused, engine.begin() as conn:
            conn.execute(text(statement), {"pending": item_id, "decided": decided_id})
        assert refused.value.orig.sqlstate == "42501", statement
        assert refused.value.orig.diag.message_primary == message, statement
        assert self._counts(engine) == before == [2, 1, 1]
        kept = sql_store.get_item(decided_id)
        assert (kept.status, kept.decision_note, kept.title) == ("accepted", "ok", "Avis fictif 2")
        assert sql_store.get_item(item_id).title == "Avis fictif 1"

    @pytest.mark.parametrize("statement, message", REFUSED)
    def test_each_refusal_comes_from_its_trigger(self, sql_store, engine, statement, message):
        """Drop the triggers inside one transaction: the same statement then goes through (rolled back after)."""
        item_id, decided_id = self._seed(sql_store)
        with engine.connect() as conn:
            for trigger, table in TRIGGERS[statement]:
                conn.execute(text(f"DROP TRIGGER {trigger} ON proc_watch.{table}"))
            conn.execute(text(statement), {"pending": item_id, "decided": decided_id})  # no refusal now
            conn.rollback()
        assert self._counts(engine) == [2, 1, 1]

    @pytest.mark.parametrize("assignment", [
        "title = 'Autre'", "reference = 'X'", "published_on_text = '2026-01-01'", "published_on = '2026-01-01'",
        "excerpt = 'Autre'", "link = 'https://portal.example.test/other'", "first_seen_at = now()", "run_id = 99"])
    def test_pending_item_data_fields_are_immutable(self, sql_store, engine, assignment):
        item_id, _ = self._seed(sql_store)
        before = sql_store.get_item(item_id)
        with pytest.raises(DBAPIError) as refused, engine.begin() as conn:
            conn.execute(text(f"UPDATE proc_watch.items SET {assignment} WHERE id = :id"), {"id": item_id})
        assert refused.value.orig.sqlstate == "42501"
        assert refused.value.orig.diag.message_primary == "proc_watch.items: the data fields are immutable"
        assert sql_store.get_item(item_id) == before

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
        for round_ in range(5):
            run = sql_store.start_run(NOW)
            item, _ = sql_store.insert_item(entry(round_ + 1), run, NOW)
            barrier = threading.Barrier(2)
            results, errors = {}, []

            def decide(name, decision, actor):
                try:
                    barrier.wait(timeout=10)
                    results[name] = sql_store.decide(item.id, decision, actor, name, LATER)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            threads = [threading.Thread(target=decide, args=("a", "accepted", ADMIN)),
                       threading.Thread(target=decide, args=("b", "rejected", OTHER))]
            [t.start() for t in threads]
            [t.join(timeout=30) for t in threads]
            assert errors == []
            assert sorted(results) == ["a", "b"]
            winners = [k for k, v in results.items() if v is not None]
            assert len(winners) == 1  # exactly one decision is applied, the other gets None
            loser = "b" if winners[0] == "a" else "a"
            assert results[loser] is None
            kept = sql_store.get_item(item.id)
            assert kept.decision_note == winners[0] and kept.status == results[winners[0]].status
            assert kept.decided_by_id == ("u-admin" if winners[0] == "a" else "u-other")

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

    def test_sql_refuses_summary_update_and_delete(self, sql_store, engine):
        item_id, _ = self._seed(sql_store)
        for statement in ("UPDATE proc_watch.summaries SET text = 'réécrit' WHERE item_id = :id",
                          "DELETE FROM proc_watch.summaries WHERE item_id = :id",
                          "TRUNCATE proc_watch.summaries"):
            with pytest.raises(DBAPIError) as refused, engine.begin() as conn:
                conn.execute(text(statement), {"id": item_id})
            assert refused.value.orig.sqlstate == "42501", statement
        assert sql_store.get_item(item_id).summary.text == "Résumé."
        assert sql_store.insert_summary(item_id, "Autre.", LATER) is False
        with pytest.raises(DBAPIError) as refused, engine.begin() as conn:  # the table checks the length itself
            conn.execute(text("INSERT INTO proc_watch.summaries VALUES (:id, '', now())"), {"id": item_id + 100})
        assert refused.value.orig.sqlstate in {"23503", "23514"}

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
