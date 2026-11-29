"""dalila_widget SQL store on a migrated temporary database: every shared store case, the database-level origin
guarantee, concurrent inserts and the hash-only storage. All data is invented."""
import threading
from datetime import timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy import inspect

from kernel import migrations
from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.dalila_widget.adapters import sql as sql_adapter
from modules.dalila_widget.adapters.sql import SCHEMA, SqlKeyStore, make_engine
from modules.dalila_widget.models import KeyRefused
from modules.dalila_widget.tests import store_cases
from modules.dalila_widget.tests.store_cases import T0, record

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

TABLES = ("site_keys", "site_key_origins")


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
    def factory() -> SqlKeyStore:
        with engine.begin() as conn:
            conn.execute(sa.text(f'TRUNCATE {", ".join(f"{SCHEMA}.{t}" for t in TABLES)} CASCADE'))
        return SqlKeyStore(engine)
    return factory


@pytest.mark.parametrize("case", store_cases.ALL_CASES, ids=lambda c: c.__name__)
def test_shared_store_case(case, make_store):
    case(make_store())


def test_tables_and_partial_unique_index_exist(engine):
    insp = inspect(engine)
    assert set(insp.get_table_names(schema=SCHEMA)) == {"alembic_version", *TABLES}
    assert {c["name"] for c in insp.get_columns("site_keys", schema=SCHEMA)} == {
        "key_id", "site", "secret_sha256", "rate_limit_per_minute", "legacy_origin_only",
        "legacy_origin_rate_limit_per_minute", "issued_at", "issued_by", "revoked_at", "revoked_by"}
    index = {i["name"]: i for i in insp.get_indexes("site_key_origins", schema=SCHEMA)}[sql_adapter.ORIGIN_INDEX]
    assert index["unique"] and index["column_names"] == ["origin"]
    assert "active" in index["dialect_options"]["postgresql_where"]


def test_database_refuses_two_active_rows_for_one_origin(engine, make_store):
    make_store().insert(record("aaaaaaaaaaaa", ("https://one.example",)))
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(sa.text(
                f"INSERT INTO {SCHEMA}.site_keys (key_id, site, secret_sha256, rate_limit_per_minute, issued_at, "
                "issued_by) VALUES ('bbbbbbbbbbbb', 's', 'h', 1, now(), 'a')"))
            conn.execute(sa.text(
                f"INSERT INTO {SCHEMA}.site_key_origins (key_id, origin, position, active) "
                "VALUES ('bbbbbbbbbbbb', 'https://one.example', 0, true)"))


def test_only_the_hash_is_stored_and_flag_defaults_false(engine, make_store):
    make_store().insert(record())
    with engine.connect() as conn:
        row = conn.execute(sa.text(f"SELECT * FROM {SCHEMA}.site_keys")).mappings().one()
    assert row["secret_sha256"] == record().secret_sha256
    assert row["legacy_origin_only"] is False and row["legacy_origin_rate_limit_per_minute"] is None
    assert "secret" not in row and "key" not in row


def test_revoke_deactivates_all_origins_in_the_database(engine, make_store):
    store = make_store()
    store.insert(record(origins=("https://one.example", "https://two.example")))
    store.revoke("aaaaaaaaaaaa", T0 + timedelta(days=1), "boss")
    with engine.connect() as conn:
        actives = conn.execute(sa.text(f"SELECT count(*) FROM {SCHEMA}.site_key_origins WHERE active")).scalar_one()
    assert actives == 0


def test_origin_order_is_preserved(make_store):
    store = make_store()
    store.insert(record(origins=("https://z.example", "https://a.example", "https://m.example")))
    assert store.get("aaaaaaaaaaaa").allowed_origins == ["https://z.example", "https://a.example", "https://m.example"]


def test_concurrent_inserts_of_one_origin_exactly_one_succeeds(make_store):
    store = make_store()
    barrier = threading.Barrier(2)
    results: list[str] = []

    def run(key_id: str) -> None:
        barrier.wait()
        try:
            store.insert(record(key_id, ("https://race.example",)))
            results.append("ok")
        except KeyRefused as err:
            results.append(err.reason)

    threads = [threading.Thread(target=run, args=(k,)) for k in ("aaaaaaaaaaaa", "bbbbbbbbbbbb")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok", "origin_taken"]
    assert len(store.list()) == 1


def test_make_engine_hides_parameters():
    eng = make_engine("postgresql+psycopg://u:p@localhost:1/none")
    try:
        assert eng.hide_parameters is True
    finally:
        eng.dispose()
