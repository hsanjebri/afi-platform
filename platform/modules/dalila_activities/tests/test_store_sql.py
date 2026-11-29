"""dalila_activities SQL store on a migrated temporary database: every shared store case, the drift guard, the
database-level uniqueness guarantees, the zone lock and the module's engine. All data is invented."""
import logging
import threading
from datetime import timedelta

import pytest
import sqlalchemy as sa
from alembic import command
from sqlalchemy import CheckConstraint, Engine, Table, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_activities.adapters import sql as sql_adapter
from modules.dalila_activities.adapters.sql import SqlStore, make_engine
from modules.audit import contract as audit
from modules.dalila_activities import review
from modules.dalila_activities.contract import (
    ACTION_CONFIRMATION_ABANDONED, SCHEMA, Actor, DocumentNotFound, ReviewRefused, RowNotFound, ZoneDocumentRef,
)
from modules.dalila_activities.settings import get_settings
from modules.dalila_activities.vocabulary import load_vocabulary
from modules.dalila_activities.tests import store_cases
from modules.dalila_activities.tests.store_cases import (
    ALICE, BOB, T0, ZONE, activate, begin, edit, extract, fingerprint, proposed, states,
)

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

TABLES = ("zone_locks", "documents", "pages", "activity_rows", "confirmations", "confirmed_rows")


def _type(column_type) -> str:
    return str(column_type.compile(dialect=postgresql.dialect()))


def table_differences(engine: Engine, table: Table) -> list[str]:
    """Column names, types, nullability, primary key, indexed columns and check constraint names."""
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
    indexed = {(i["name"], tuple(i["column_names"]), bool(i["unique"])) for i in
               insp.get_indexes(table.name, schema=table.schema)}
    if indexed != {(i.name, tuple(c.name for c in i.columns), bool(i.unique)) for i in table.indexes}:
        out.append(f"{table.name}: indexes differ")
    checks = {c["name"] for c in insp.get_check_constraints(table.name, schema=table.schema)}
    if checks != {c.name for c in table.constraints if isinstance(c, CheckConstraint)}:
        out.append(f"{table.name}: check constraints differ")
    return out


@pytest.fixture(scope="module")
def engine():
    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            yield eng
        finally:
            eng.dispose()


@pytest.fixture
def make_store(engine):
    """A factory of an empty store: every table is cleared and the identities restart (cases rely on ids from 1)."""
    def factory() -> SqlStore:
        with engine.begin() as conn:
            conn.execute(sa.text(f'TRUNCATE {", ".join(f"{SCHEMA}.{t}" for t in TABLES)} RESTART IDENTITY CASCADE'))
        return SqlStore(engine)
    return factory


@pytest.mark.parametrize("case", store_cases.ALL_CASES, ids=lambda c: c.__name__)
def test_shared_store_case(case, make_store):
    case(make_store)


# ------------------------------------------------------------------ errors mirror the memory store

def test_errors_mirror_the_memory_store(make_store):
    store = make_store()
    document = extract(store)
    with pytest.raises(ValueError):
        extract(store)  # the same document version twice
    with pytest.raises(ValueError):
        store.save_extraction(ZONE, 2, "x.pdf", "e" * 64, [(1, "text_layer", "a"), (1, "ocr", "b")], [], T0)
    assert store.list_documents(ZONE) == [document]  # the refused writes left nothing behind
    with pytest.raises(DocumentNotFound):
        store.make_current(999, T0)
    with pytest.raises(DocumentNotFound):
        store.insert_row(store_cases.NewRow(kind="activity", zone_code=ZONE, activity_id="glass", status="forbidden",
                                            document_id=999, page=1, quote="Le verre est interdit ici."), "person")
    with pytest.raises(DocumentNotFound):  # a document of another zone
        store.insert_row(store_cases.NewRow(kind="activity", zone_code=ZONE + 1, activity_id="glass",
                                            status="forbidden", document_id=document.id, page=1,
                                            quote="Le verre est interdit ici."), "person")
    row = store.list_rows(ZONE)[0]
    with pytest.raises(RowNotFound):
        store.save_row(row.model_copy(update={"id": 999}), 1)
    with pytest.raises(LookupError):
        store.activate_confirmation(999, fingerprint)


# ------------------------------------------------------------------ migration and indexes

def test_tables_match_the_migration(engine):
    for table in sql_adapter.metadata.tables.values():
        assert table_differences(engine, table) == [], table.name
    assert set(inspect(engine).get_table_names(schema=SCHEMA)) == {"alembic_version", *TABLES}


def test_downgrade_removes_exactly_what_upgrade_created():
    owner = next(o for o in migrations.owners() if o.name == "dalila_activities")

    def relations(conn) -> set[str]:
        return {r[0] for r in conn.execute(sa.text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            f"WHERE n.nspname = '{SCHEMA}'"))}

    with temporary_database() as url:
        eng = guarded_engine(url)
        try:
            migrations.upgrade(engine=eng)
            with eng.connect() as conn:
                full = relations(conn)
            assert set(TABLES) <= full
            with eng.begin() as conn:
                command.downgrade(migrations._config(owner, conn), "dalila_activities_0001")
            with eng.connect() as conn:
                assert relations(conn) == {"alembic_version", "alembic_version_pkc"}
            assert migrations.current(engine=eng)["dalila_activities"] == "dalila_activities_0001"
            with eng.begin() as conn:
                command.upgrade(migrations._config(owner, conn), "head")
            with eng.connect() as conn:
                assert relations(conn) == full
        finally:
            eng.dispose()


def _insert_document(conn, zone_document_id=1, sha="a" * 64, current=True):
    conn.execute(sa.text(
        f"INSERT INTO {SCHEMA}.documents (zone_code, zone_document_id, file_name, sha256, page_count, read_at,"
        " last_read_at, current) VALUES (7, :d, 'f.pdf', :s, 1, now(), now(), :c)"),
        {"d": zone_document_id, "s": sha, "c": current})


def _insert_confirmation(conn, zone=7, state="active", nonce="n"):
    conn.execute(sa.text(
        f"INSERT INTO {SCHEMA}.confirmations (zone_code, state, fingerprint, vocabulary_fingerprint,"
        " vocabulary_status, row_count, accepted_incomplete, unread_pages, unread_documents, confirmed_by_id,"
        " confirmed_by_name, confirmed_at, nonce, audit_key) VALUES (:z, :st, 'f', 'v', 's', 0, false, 0, 0, 'a', 'A',"
        " now(), :n, 'k')"), {"z": zone, "st": state, "n": nonce})


def test_second_active_confirmation_violates_the_index(make_store, engine):
    make_store()
    with pytest.raises(IntegrityError, match="uq_confirmations_one_active"):
        with engine.begin() as conn:
            _insert_confirmation(conn, state="active", nonce="n1")
            _insert_confirmation(conn, state="active", nonce="n2")
    with engine.begin() as conn:  # other zone, or a non-active state, is fine
        _insert_confirmation(conn, state="active", nonce="n3")
        _insert_confirmation(conn, zone=8, state="active", nonce="n4")
        _insert_confirmation(conn, state="superseded", nonce="n5")


def test_second_current_version_violates_the_index(make_store, engine):
    make_store()
    with pytest.raises(IntegrityError, match="uq_documents_one_current"):
        with engine.begin() as conn:
            _insert_document(conn, sha="a" * 64)
            _insert_document(conn, sha="b" * 64)
    with engine.begin() as conn:
        _insert_document(conn, sha="a" * 64)
        _insert_document(conn, sha="b" * 64, current=False)
        _insert_document(conn, zone_document_id=2, sha="a" * 64)


def test_same_document_and_hash_twice_violates_the_index(make_store, engine):
    make_store()
    with pytest.raises(IntegrityError, match="uq_documents_zone_document_sha"):
        with engine.begin() as conn:
            _insert_document(conn, sha="a" * 64, current=False)
            _insert_document(conn, sha="a" * 64, current=False)


def test_nonce_is_unique(make_store, engine):
    make_store()
    with pytest.raises(IntegrityError, match="uq_confirmations_nonce"):
        with engine.begin() as conn:
            _insert_confirmation(conn, state="superseded", nonce="same")
            _insert_confirmation(conn, state="superseded", nonce="same")


def test_row_checks_hold_in_the_database(make_store, engine):
    store = make_store()
    document = extract(store)
    base = (f"INSERT INTO {SCHEMA}.activity_rows (zone_code, kind, activity_id, status, condition, document_id, page,"
            " quote, proposed_by, version, created_at, updated_at, state) VALUES (7, :k, 'x', :s, :c, :d, 1, 'q', "
            "'person', 1, now(), now(), 'pending')")
    for kind, status, condition in (("activity", "conditional", None), ("activity", "forbidden", "cond"),
                                    ("adjacency", "allowed", None)):
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(sa.text(base), {"k": kind, "s": status, "c": condition, "d": document.id})


# ------------------------------------------------------------------ the zone lock

def _write_cases(store):
    """One call per write method of the store, each for zone ZONE, prepared before the lock is held."""
    first = extract(store)
    second = extract(store, sha="b" * 64, at=T0 + timedelta(hours=1), rows=[])
    row = store.list_rows(ZONE)[0]
    pending = begin(store, ALICE, nonce="n-pending")
    failing = begin(store, BOB, nonce="n-failing")
    new = store_cases.NewRow(kind="activity", zone_code=ZONE, activity_id="glass", status="forbidden",
                             document_id=second.id, page=1, quote="Le verre est interdit ici.")
    return {
        "save_extraction": lambda: extract(store, sha="c" * 64, at=T0 + timedelta(hours=2), rows=[]),
        "make_current": lambda: store.make_current(first.id, T0 + timedelta(hours=3)),
        "insert_row": lambda: store.insert_row(new, "person"),
        "save_row": lambda: store.save_row(row.model_copy(update={"status": "allowed"}), row.version),
        "begin_confirmation": lambda: begin(store, ALICE, nonce="n-new"),
        "activate_confirmation": lambda: activate(store, pending),
        "fail_confirmation": lambda: store.fail_confirmation(failing.id),
    }


@pytest.mark.parametrize("name", ["save_extraction", "make_current", "insert_row", "save_row", "begin_confirmation",
                                  "activate_confirmation", "fail_confirmation"])
def test_row_write_waits_for_the_zone_lock(name, make_store):
    store = make_store()
    write = _write_cases(store)[name]
    done, errors = threading.Event(), []

    def worker():
        try:
            write()
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
        finally:
            done.set()

    thread = threading.Thread(target=worker)
    with store.zone_lock(ZONE):
        thread.start()
        assert not done.wait(0.3), f"{name} did not wait for the zone lock"
    assert done.wait(5), f"{name} did not finish after the lock was released"
    thread.join()
    assert not errors


def test_a_write_to_another_zone_does_not_wait(make_store):
    store = make_store()
    extract(store)
    done = threading.Event()
    thread = threading.Thread(target=lambda: (extract(store, sha="d" * 64, zone=ZONE + 1, zone_document_id=9),
                                              done.set()))
    with store.zone_lock(ZONE):
        thread.start()
        assert done.wait(5)
    thread.join()


def test_lock_row_is_created_once_per_zone(make_store, engine):
    store = make_store()
    for _ in range(3):
        with store.zone_lock(ZONE):
            pass
    with engine.connect() as conn:
        assert conn.execute(sa.text(f"SELECT zone_code FROM {SCHEMA}.zone_locks")).scalars().all() == [ZONE]


def test_concurrent_activations_of_one_table_leave_one_active(make_store):
    store = make_store()
    extract(store)
    attempts = [begin(store, ALICE, nonce="n-a"), begin(store, BOB, nonce="n-b")]
    results, errors = [], []
    barrier = threading.Barrier(2)

    def worker(attempt):
        try:
            barrier.wait()
            results.append(activate(store, attempt)[0])
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(a,)) for a in attempts]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(results) == ["activated", "already_confirmed"]
    active = [a for a in (store.get_confirmation(c.id) for c in attempts) if a.state == "active"]
    assert len(active) == 1 and store.active_confirmation(ZONE).id == active[0].id
    assert states(store) == [(1, "confirmed", 1), (2, "confirmed", 1)]


def test_activation_switch_is_one_transaction(make_store, engine):
    """A failure after the old confirmation is superseded rolls the switch back."""
    store = make_store()
    extract(store)
    first = begin(store, nonce="n1")
    activate(store, first)
    edit(store, 1, status="allowed", state="pending")  # a row the next activation would mark confirmed
    second = begin(store, BOB, nonce="n2")
    with engine.begin() as conn:  # a check that makes the row update of the activation fail
        conn.execute(sa.text(f"ALTER TABLE {SCHEMA}.activity_rows ADD CONSTRAINT ck_boom CHECK (state <> 'confirmed' "
                             "OR version > 1000)  NOT VALID"))
    try:
        with pytest.raises(IntegrityError):
            activate(store, second)
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text(f"ALTER TABLE {SCHEMA}.activity_rows DROP CONSTRAINT ck_boom"))
    assert store.active_confirmation(ZONE).id == first.id
    assert store.get_confirmation(first.id).state == "active"
    assert store.get_confirmation(second.id).state == "pending_audit"


# ------------------------------------------------------------------ engine

def test_engine_options_and_filter():
    engine = make_engine("postgresql+psycopg://x:y@127.0.0.1:1/n")
    try:
        assert engine.hide_parameters is True and engine.pool._pre_ping is True
        assert engine.logger.name == "sqlalchemy.engine.Engine.dalila_activities"
        record = logging.LogRecord("x", logging.DEBUG, "f", 1, "row (%r)", ("secret",), None)
        assert not engine.logger.filter(record)
        record.levelno = logging.INFO
        assert engine.logger.filter(record)
        engine2 = make_engine("postgresql+psycopg://x:y@127.0.0.1:1/n")
        engine2.dispose()
        assert sum(isinstance(f, sql_adapter._InfoAndAbove) for f in engine.logger.filters) == 1  # added once
    finally:
        engine.dispose()


def test_engine_debug_logs_carry_no_document_text(engine, caplog):
    marker = "Marqueur Fictif 7Q2X de page"
    for name in ("", "sqlalchemy", "sqlalchemy.engine"):
        caplog.set_level(logging.DEBUG, logger=name)
    url = engine.url.render_as_string(hide_password=False)
    own = make_engine(url)
    try:
        store = SqlStore(own)
        with engine.begin() as conn:
            conn.execute(sa.text(f'TRUNCATE {", ".join(f"{SCHEMA}.{t}" for t in TABLES)} RESTART IDENTITY CASCADE'))
        document = store.save_extraction(ZONE, 1, "f.pdf", "a" * 64, [(1, "text_layer", marker)],
                                         [proposed(quote=marker)], T0)
        assert store.get_page(document.id, 1).text == marker
        store.list_rows(ZONE)
    finally:
        own.dispose()
    assert caplog.records and not any(marker in r.getMessage() for r in caplog.records)
    assert not any(r.levelno < logging.INFO for r in caplog.records if r.name.endswith("dalila_activities"))


# ------------------------------------------------------------------ vocabulary re-read during confirmation

class _ZoneDirectory:
    def zone_exists(self, zone_code):
        return zone_code == ZONE

    def zone_documents(self, zone_code):
        return [ZoneDocumentRef(id=1, zone_code=ZONE, doc_type="cahier_charges", file_name="f.pdf")]

    def all_documents(self):
        return self.zone_documents(ZONE)


def test_confirmation_rechecks_vocabulary_before_activation(make_store):
    store = make_store()
    vocab = load_vocabulary(get_settings().config_path())
    store.save_extraction(ZONE, 1, "specs.pdf", "a" * 64, [(1, "text_layer", "page one")],
                          [proposed().model_copy(update={"activity_id": "chemical"})], T0)
    expected = review.table_fingerprint(store.list_rows(ZONE), store.list_documents(ZONE), vocab.fingerprint)
    moved = vocab.model_copy(update={"fingerprint": "moved"})
    queue = [vocab, moved]

    with pytest.raises(ReviewRefused) as excinfo:
        review.confirm_zone(store, _ZoneDirectory(), vocab, ZONE, expected, ALICE,
                            current_vocabulary=lambda: queue.pop(0))
    assert excinfo.value.reason == "superseded"
    assert store.active_confirmation(ZONE) is None
    abandoned = [e for e in audit.list_events(f"zone:{ZONE}", module="dalila_activities")
                 if e.action == ACTION_CONFIRMATION_ABANDONED]
    assert len(abandoned) == 1 and abandoned[0].actor == "alice"
