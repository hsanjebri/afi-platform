"""Store conformance (memory and PostgreSQL), bounds and failure modes. Every value is invented."""
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.guards import store as store_module
from modules.guards.contract import EgressRecord, GuardsRefused, GuardsUnavailable, MappingNotFound
from modules.guards.store import MemoryStore, SqlStore, make_engine, placeholder

needs_db = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]
MARKER = "Fakename Alpha 00000000"


@pytest.fixture
def migrated_url():
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            migrations.upgrade(engine=engine)
            yield url
        finally:
            engine.dispose()


@pytest.fixture
def sql_store(migrated_url):
    engine = make_engine(migrated_url)
    try:
        yield SqlStore(engine)
    finally:
        engine.dispose()


@pytest.fixture(params=["memory", pytest.param("sql", marks=needs_db)])
def store(request):
    if request.param == "memory":
        return request.getfixturevalue("memory_store")
    return request.getfixturevalue("sql_store")


@pytest.fixture
def memory_store():
    return MemoryStore()


def record(at, **over):
    fields = dict(at=at, task="proc.legal_qa", provider="fake", model="llama3.1:8b", level="confidential",
                  mapping_id=str(uuid.uuid4()), findings=["cin", "amount"], replaced=2, blocked=True,
                  payload_digest="a" * 64)
    return EgressRecord(**(fields | over))


# conformance: memory and PostgreSQL

def test_assign_is_stable_per_scope(store):
    m1, i1, p1 = store.assign("scope-a", [("bidder", "k1", "Societe Fictive Omega"), ("amount", "1000 DT", "1000 DT")])
    m2, i2, p2 = store.assign("scope-a", [("amount", "1000 DT", "1000 DT"), ("bidder", "k2", "Societe Fictive Beta"),
                                          ("bidder", "k1", "Societe Fictive Omega")])
    assert m1 == m2 and i1 != i2
    assert p1[("bidder", "k1")] == "[BIDDER_A]" and p1[("amount", "1000 DT")] == "[AMOUNT_A]"
    assert p2[("bidder", "k1")] == "[BIDDER_A]" and p2[("amount", "1000 DT")] == "[AMOUNT_A]"
    assert p2[("bidder", "k2")] == "[BIDDER_B]"
    assert store.assign("scope-a", [])[0] == m1


def test_scopes_are_independent(store):
    m1, _, p1 = store.assign("scope-a", [("person", "k", "Fakename Alpha")])
    m2, _, p2 = store.assign("scope-b", [("person", "other", "Fakename Beta")])
    assert m1 != m2
    assert p1[("person", "k")] == p2[("person", "other")] == "[PERSON_A]"
    assert ("person", "k") not in p2


def test_placeholder_letters():
    assert [placeholder("bidder", n) for n in (1, 26, 27, 52, 53, 702, 703)] == [
        "[BIDDER_A]", "[BIDDER_Z]", "[BIDDER_AA]", "[BIDDER_AZ]", "[BIDDER_BA]", "[BIDDER_ZZ]", "[BIDDER_AAA]"]
    assert placeholder("reference", 1) == "[REF_A]" and placeholder("amount", 2) == "[AMOUNT_B]"
    assert placeholder("person", 475254) == "[PERSON_ZZZZ]"
    for bad in (0, -1, 475255):
        with pytest.raises(GuardsRefused):
            placeholder("person", bad)
    with pytest.raises(GuardsRefused):
        placeholder("other", 1)


def test_27th_distinct_value_gets_aa(store):
    items = [("reference", f"ref-{n:02d}", f"ref-{n:02d}") for n in range(27)]
    _, _, mapping = store.assign("scope-a", items)
    assert mapping[("reference", "ref-25")] == "[REF_Z]" and mapping[("reference", "ref-26")] == "[REF_AA]"


def test_each_assign_is_a_new_issue_with_its_written_forms(store):
    key = ("amount", "1000 DT")
    m, i1, p = store.assign("scope-a", [("amount", "1000 DT", "١٠٠٠ DT".replace("١٠٠٠", "1000"))])
    _, i2, p2 = store.assign("scope-a", [("amount", "1000 DT", "1000  DT"), ("amount", "1000 DT", "ignored")])
    assert p[key] == p2[key] and i1 != i2
    assert store.lookup_issue(i1) == (m, {"[AMOUNT_A]": "1000 DT"})
    assert store.lookup_issue(i2) == (m, {"[AMOUNT_A]": "1000  DT"})  # first form of that call, byte for byte


def test_lookup_unknown_and_malformed_issue(store):
    for bad in (str(uuid.uuid4()), "not-a-uuid", "", str(uuid.uuid4()).upper(), "x' OR '1'='1"):
        with pytest.raises(MappingNotFound) as raised:
            store.lookup_issue(bad)
        assert raised.value.__cause__ is None and raised.value.__context__ is None
        assert not bad or bad not in str(raised.value)


def test_invalid_kind_is_refused(store):
    with pytest.raises(GuardsRefused):
        store.assign("scope-a", [("other", "k", "v")])


def test_digest_key_is_stable_32_bytes(store):
    key = store.digest_key()
    assert isinstance(key, bytes) and len(key) == 32 and store.digest_key() == key
    assert key != MemoryStore().digest_key()


def test_egress_append_and_list(store):
    base = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    stored = [store.append_egress(record(base + timedelta(minutes=n))) for n in (0, 2, 1)]
    assert all(s.id for s in stored) and len({s.id for s in stored}) == 3
    assert stored[0].payload_digest == "a" * 64 and stored[0].findings == ["cin", "amount"]
    assert stored[0].replaced == 2 and stored[0].blocked is True and stored[0].level == "confidential"
    listed = store.list_egress(None, 100)
    assert [r.at for r in listed] == [base + timedelta(minutes=n) for n in (2, 1, 0)]
    assert [r.id for r in store.list_egress(None, 1)] == [stored[1].id]
    assert [r.at for r in store.list_egress(base + timedelta(minutes=1), 100)] == [
        base + timedelta(minutes=2), base + timedelta(minutes=1)]  # since is inclusive
    assert store.list_egress(base + timedelta(hours=1), 100) == []
    assert store.append_egress(record(base, mapping_id=None, findings=[])).mapping_id is None


def test_ping(store):
    assert store.ping() is None


# PostgreSQL only

@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_concurrent_assign_same_scope(sql_store):
    results, errors = {}, []
    barrier = threading.Barrier(4)

    def worker(n):
        try:
            barrier.wait(timeout=5)
            results[n] = sql_store.assign("new-scope", [("bidder", "shared", "Societe Fictive Omega"),
                                                        ("bidder", f"own-{n}", f"Societe Fictive {n}")])
        except Exception as exc:  # reported below
            errors.append(type(exc).__name__)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)
    assert not errors and len(results) == 4
    assert len({r[0] for r in results.values()}) == 1
    assert len({r[2][("bidder", "shared")] for r in results.values()}) == 1
    letters = {r[2][("bidder", f"own-{n}")] for n, r in results.items()} | {results[0][2][("bidder", "shared")]}
    assert len(letters) == 5  # no placeholder is given twice


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_egress_log_is_append_only(migrated_url, sql_store):
    stored = sql_store.append_egress(record(datetime(2026, 1, 1, tzinfo=timezone.utc)))
    engine = guarded_engine(migrated_url)
    try:
        for statement in ("UPDATE guards.egress_log SET blocked = false",
                          "DELETE FROM guards.egress_log", "TRUNCATE guards.egress_log"):
            with pytest.raises(DBAPIError):
                with engine.begin() as conn:
                    conn.execute(text(statement))
        columns = {r[0] for r in engine.connect().execute(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'guards' AND table_name = 'egress_log'"))}
    finally:
        engine.dispose()
    assert columns == {"id", "at", "task", "provider", "model", "level", "mapping_id", "findings",
                       "replaced", "blocked", "payload_digest"}
    assert [r.id for r in sql_store.list_egress(None, 10)] == [stored.id]


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_lock_wait_is_bounded(migrated_url, sql_store):
    sql_store.assign("held", [])
    holder = guarded_engine(migrated_url)
    try:
        with holder.connect() as conn:
            conn.execute(text("SELECT mapping_id FROM guards.pseudonym_scopes WHERE scope = 'held' FOR UPDATE"))
            started = time.monotonic()
            with pytest.raises(GuardsUnavailable) as raised:
                sql_store.assign("held", [("person", "k", MARKER)])
            assert time.monotonic() - started < 4
            assert raised.value.__cause__ is None and raised.value.__context__ is None
            assert MARKER not in str(raised.value) and MARKER not in repr(raised.value)
            conn.rollback()
    finally:
        holder.dispose()
    assert sql_store.assign("held", [("person", "k", MARKER)])[2][("person", "k")] == "[PERSON_A]"


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_pool_exhaustion_fails_closed(migrated_url):
    engine = make_engine(migrated_url, pool_size=1)
    try:
        held = engine.connect()
        try:
            started = time.monotonic()
            with pytest.raises(GuardsUnavailable) as raised:
                SqlStore(engine).ping()
            assert time.monotonic() - started < 4
            assert raised.value.__cause__ is None and raised.value.__context__ is None
        finally:
            held.close()
        SqlStore(engine).ping()  # the pool recovers once the connection is returned
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_session_timeouts_are_set(migrated_url):
    def show(conn):
        return [conn.execute(text(f"SHOW {name}")).scalar_one() for name in ("statement_timeout", "lock_timeout")]

    own = make_engine(migrated_url)
    elsewhere = guarded_engine(migrated_url)  # an engine built elsewhere gets the same bound
    try:
        assert SqlStore(own)._run(show) == ["2s", "2s"]
        assert SqlStore(elsewhere)._run(show) == ["2s", "2s"]
    finally:
        own.dispose()
        elsewhere.dispose()


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_unmigrated_database_fails_closed():
    with temporary_database() as url:
        engine = make_engine(url)
        try:
            s = SqlStore(engine)
            calls = [lambda: s.assign("scope", [("person", "k", MARKER)]), lambda: s.lookup_issue(str(uuid.uuid4())),
                     s.digest_key, lambda: s.append_egress(record(datetime(2026, 1, 1, tzinfo=timezone.utc))),
                     lambda: s.list_egress(None, 10)]
            for call in calls:
                with pytest.raises(GuardsUnavailable) as raised:
                    call()
                assert raised.value.__cause__ is None and raised.value.__context__ is None
                assert MARKER not in str(raised.value)
        finally:
            engine.dispose()


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_missing_digest_key_fails_closed(migrated_url, sql_store):
    engine = guarded_engine(migrated_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM guards.digest_key"))
    finally:
        engine.dispose()
    with pytest.raises(GuardsUnavailable):
        sql_store.digest_key()


# not integration: runs in CI

def test_unreachable_database_fails_closed():
    engine = make_engine("postgresql+psycopg://nobody:nopass@127.0.0.1:1/none")
    try:
        started = time.monotonic()
        with pytest.raises(GuardsUnavailable) as raised:
            SqlStore(engine).assign("scope", [("person", "k", MARKER)])
        assert time.monotonic() - started < 4
        assert raised.value.__cause__ is None and raised.value.__context__ is None
        assert MARKER not in str(raised.value) and "nopass" not in str(raised.value)
    finally:
        engine.dispose()


def test_make_engine_settings(monkeypatch):
    seen = {}
    real = store_module.create_engine

    def spy(url, **kwargs):
        seen.update(kwargs)
        return real(url, **kwargs)

    monkeypatch.setattr(store_module, "create_engine", spy)
    engine = make_engine("postgresql+psycopg://nobody:nopass@127.0.0.1:1/none")
    try:
        assert engine.hide_parameters is True
        assert seen["logging_name"] == store_module.ENGINE_LOGGING_NAME
        assert engine.logger.name == "sqlalchemy.engine.Engine.guards"
        other = make_engine("postgresql+psycopg://x:y@127.0.0.1:1/n")
        other.dispose()
        filters = [f for f in engine.logger.filters if isinstance(f, store_module._InfoAndAbove)]
        assert len(filters) == 1  # building a second engine does not stack filters
        debug = logging.LogRecord("x", logging.DEBUG, "f", 1, "Row ('original')", None, None)
        info = logging.LogRecord("x", logging.INFO, "f", 1, "SELECT 1", None, None)
        assert filters[0].filter(debug) is False and filters[0].filter(info) is True
        assert engine.logger.filter(debug) is False
        assert engine.pool.size() == 5 and engine.pool._max_overflow == 0 and engine.pool._timeout == 2
        assert engine.pool._pre_ping is True
        assert seen["pool_size"] == 5 and seen["max_overflow"] == 0 and seen["pool_timeout"] == 2
        assert seen["pool_pre_ping"] is True and seen["hide_parameters"] is True
        args = seen["connect_args"]
        assert args["connect_timeout"] == 2
        assert args["keepalives_idle"] == 2 and args["keepalives_interval"] == 1 and args["keepalives_count"] == 2
        for setting in ("statement_timeout=2000", "lock_timeout=2000", "idle_in_transaction_session_timeout=10000"):
            assert f"-c {setting}" in args["options"]
        assert make_engine("postgresql+psycopg://x:y@127.0.0.1:1/n", pool_size=1).pool.size() == 1
    finally:
        engine.dispose()


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_engine_debug_logs_carry_no_row(migrated_url, caplog):
    for name in ("", "sqlalchemy.engine"):
        caplog.set_level(logging.DEBUG, logger=name)
    engine = make_engine(migrated_url)
    try:
        sql = SqlStore(engine)
        _, issue_id, _ = sql.assign("scope-fake", [("bidder", "societefictiveomega", "Societe Fictive Omega")])
        key = sql.digest_key()
        sql.lookup_issue(issue_id)
        engine_records = [r for r in caplog.records if r.name.startswith("sqlalchemy.engine")]
        assert any("guards.pseudonym_issue_entries" in r.getMessage() for r in engine_records)
        assert "Societe Fictive Omega" not in caplog.text
        assert repr(key) not in caplog.text and key.hex() not in caplog.text
        assert not [r for r in engine_records if r.levelno < logging.INFO]
    finally:
        engine.dispose()
