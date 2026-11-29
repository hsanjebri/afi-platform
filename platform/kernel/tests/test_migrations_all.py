"""Full upgrade on an empty database and runtime schema-isolation checks.

What these checks cannot catch: they inspect catalogue objects (schemas, extensions, relations, foreign
keys, view dependencies), so a query that reads another schema at runtime is invisible to them, and so
is a schema named through a variable, SQL assembled from pieces, or SQL outside platform/modules/.
Enforcing this in the database would take one PostgreSQL role per module with grants on its own schema
only, which is out of scope. They are checks with stated limits, not a proof.

Safety rule: every test that migrates, downgrades or writes does so inside `temporary_database()`
through `guarded_engine(url)`. The only test that reads the configured database
(`test_configured_database_matches_migrations`) issues SELECTs only. The kernel imports no module:
modules are reached through SQL and paths only.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from kernel.config import get_settings
from kernel.db import db_available
from kernel.migrations import current, downgrade, heads, owners, upgrade
from kernel.testing import guarded_engine, temporary_database

PLATFORM_DIR = Path(__file__).resolve().parents[2]

# The inventory the migrations must produce, per schema. A migration that adds a table, view or
# materialised view adds its name here in the same change. Built from the owner list, so a new module
# needs no edit until it adds a table.
EXPECTED_RELATIONS: dict[str, set[str]] = {
    **{o.name: {"alembic_version"} for o in owners()},
    "audit": {"alembic_version", "events"},
    "dalila_semantic": {"alembic_version", "concept_index", "knowledge_index"},
    "dalila_widget": {"alembic_version", "site_keys", "site_key_origins"},
    "dalila_data": {"alembic_version", "zones", "zone_outlines", "lots", "lot_holders", "lot_footprints",
                    "zone_services", "zone_amenities", "zone_documents", "zone_indicators", "chatbot_logs",
                    "chatbot_needs", "chatbot_reports", "chatbot_knowledge", "chatbot_sources", "import_runs",
                    "import_issues"},
    "dalila_activities": {"alembic_version", "zone_locks", "documents", "pages", "activity_rows", "confirmations",
                          "confirmed_rows"},
    "identity": {"alembic_version", "users", "invitations", "sessions", "sign_in_challenges",
                 "sign_in_events"},
    "inference": {"alembic_version", "calls", "recordings", "trace_deliveries", "trace_payloads"},
    "retrieval": {"alembic_version", "chunks"},
    "proc_legal": {"alembic_version", "texts", "versions", "version_languages", "articles"},
    "proc_contracts": {"alembic_version", "tender_lots", "plan_items", "lifecycle_events", "alerts",
                       "alert_history", "tender_locations", "plan_links", "bids", "committee_sessions",
                       "record_entries"},
    "proc_rules": {"alembic_version", "rule_confirmations"},
    "proc_drafts": {"alembic_version", "drafts", "draft_events"},
    "proc_execution": {"alembic_version", "deliveries", "signed_contracts", "service_orders",
                       "payment_statements", "amendments", "acceptances", "guarantees", "final_settlements"},
    "proc_watch": {"alembic_version", "items", "item_changes", "runs", "summaries"},
    "guards": {"alembic_version", "pseudonym_scopes", "pseudonym_entries", "pseudonym_issues",
               "pseudonym_issue_entries", "egress_log", "digest_key"},
    "insights": {"alembic_version", "events", "daily_summary"},
    "dalila_sources": {"alembic_version", "sources", "documents", "decisions", "runs", "run_items"},
    "dalila_learning": {"alembic_version", "evidence", "synonyms", "decisions", "runs", "night_lock"},
    "dalila_semantic": {"alembic_version", "concept_index", "knowledge_index"},
    "dalila_widget": {"alembic_version", "site_keys", "site_key_origins"},
    "public": set(),
}
EXPECTED_EXTENSIONS = {"plpgsql", "vector", "postgis"}

_NOT_USER_SCHEMA = (
    "n.nspname NOT IN ('pg_catalog', 'information_schema') "
    "AND n.nspname NOT LIKE 'pg\\_toast%' AND n.nspname NOT LIKE 'pg\\_temp%'"
)
_NOT_EXTENSION_MEMBER = (
    "NOT EXISTS (SELECT 1 FROM pg_depend e WHERE e.classid = 'pg_class'::regclass "
    "AND e.objid = c.oid AND e.deptype = 'e')"
)


def _skip_without_db():
    if not db_available():
        pytest.skip("PostgreSQL not reachable")


def schema_differences(conn) -> list[str]:
    found = {r[0] for r in conn.execute(text(
        f"SELECT n.nspname FROM pg_namespace n WHERE {_NOT_USER_SCHEMA} AND n.nspname <> 'public'"))}
    wanted = {o.name for o in owners()}
    return [f"schema {s} exists but no migration owner creates it" for s in sorted(found - wanted)] + \
           [f"schema {s} is missing" for s in sorted(wanted - found)]


def extension_differences(conn) -> list[str]:
    found = {r[0] for r in conn.execute(text("SELECT extname FROM pg_extension"))}
    return [f"unexpected extension {e}" for e in sorted(found - EXPECTED_EXTENSIONS)] + \
           [f"missing extension {e}" for e in sorted(EXPECTED_EXTENSIONS - found)]


def inventory_differences(conn, expected: dict[str, set[str]] = EXPECTED_RELATIONS) -> list[str]:
    rows = conn.execute(text(
        "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        f"WHERE c.relkind IN ('r','p','v','m','f') AND {_NOT_USER_SCHEMA} AND {_NOT_EXTENSION_MEMBER}"))
    found: dict[str, set[str]] = {}
    for schema, name in rows:
        found.setdefault(schema, set()).add(name)
    out = []
    for schema in sorted(set(found) | set(expected)):
        want, have = expected.get(schema, set()), found.get(schema, set())
        out += [f"unexpected relation {schema}.{r}" for r in sorted(have - want)]
        out += [f"missing relation {schema}.{r}" for r in sorted(want - have)]
    return out


def cross_schema_foreign_keys(conn) -> list[str]:
    rows = conn.execute(text(
        "SELECT k.conname, a.nspname, ar.relname, b.nspname, br.relname FROM pg_constraint k "
        "JOIN pg_class ar ON ar.oid = k.conrelid JOIN pg_namespace a ON a.oid = ar.relnamespace "
        "JOIN pg_class br ON br.oid = k.confrelid JOIN pg_namespace b ON b.oid = br.relnamespace "
        "WHERE k.contype = 'f' AND a.oid <> b.oid"))
    return [f"foreign key {n} crosses schemas: {s1}.{t1} -> {s2}.{t2}" for n, s1, t1, s2, t2 in rows]


def cross_schema_views(conn) -> list[str]:
    rows = conn.execute(text(
        "SELECT DISTINCT vn.nspname, v.relname, rn.nspname, r.relname "
        "FROM pg_rewrite w JOIN pg_class v ON v.oid = w.ev_class "
        "JOIN pg_namespace vn ON vn.oid = v.relnamespace "
        "JOIN pg_depend d ON d.classid = 'pg_rewrite'::regclass AND d.objid = w.oid "
        "AND d.refclassid = 'pg_class'::regclass AND d.refobjid <> v.oid "
        "JOIN pg_class r ON r.oid = d.refobjid JOIN pg_namespace rn ON rn.oid = r.relnamespace "
        "WHERE v.relkind IN ('v','m') AND vn.nspname NOT IN ('pg_catalog', 'information_schema') "
        "AND rn.nspname NOT IN ('pg_catalog', 'information_schema') AND vn.oid <> rn.oid "
        "AND NOT EXISTS (SELECT 1 FROM pg_depend e WHERE e.classid = 'pg_class'::regclass "
        "AND e.objid = v.oid AND e.deptype = 'e')"))
    return [f"view {vs}.{vn} reads {rs}.{rn}" for vs, vn, rs, rn in rows]


def revision_differences(engine: Engine) -> list[str]:
    have, want = current(engine=engine), heads()
    return [f"{o}: at {have.get(o)}, head is {h}" for o, h in want.items() if have.get(o) != h]


def assert_database_matches_migrations(engine: Engine) -> None:
    with engine.connect() as conn:
        violations = [
            *schema_differences(conn), *extension_differences(conn), *inventory_differences(conn),
            *cross_schema_foreign_keys(conn), *cross_schema_views(conn),
        ]
    violations += revision_differences(engine)
    assert not violations, "database differs from the migrations:\n" + "\n".join(violations)


def _execute(engine: Engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.execute(text(sql))


def _all_checks(engine: Engine) -> dict[str, list[str]]:
    with engine.connect() as conn:
        return {
            "schema": schema_differences(conn), "extension": extension_differences(conn),
            "inventory": inventory_differences(conn), "fk": cross_schema_foreign_keys(conn),
            "view": cross_schema_views(conn),
        } | {"revision": revision_differences(engine)}


@pytest.mark.integration
def test_upgrade_builds_every_schema_on_empty_database():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            assert_database_matches_migrations(engine)
        finally:
            engine.dispose()


@pytest.mark.integration
def test_command_upgrades_empty_database():
    _skip_without_db()
    with temporary_database() as url:
        env = os.environ | {"DATABASE_URL": url}
        for action in ("upgrade", "current"):
            done = subprocess.run([sys.executable, "-m", "kernel.migrations", action],
                                  cwd=PLATFORM_DIR, env=env, capture_output=True, timeout=300)
            assert done.returncode == 0, done.stderr.decode()
        lines = done.stdout.decode().strip().splitlines()
        assert [line.split()[0] for line in lines] == [o.name for o in owners()]
        engine = guarded_engine(url)
        try:
            assert_database_matches_migrations(engine)
        finally:
            engine.dispose()


@pytest.mark.integration
def test_configured_database_matches_migrations():
    """Read-only: SELECTs on the configured database, never upgrade, downgrade or any write."""
    _skip_without_db()
    engine = create_engine(get_settings().database_url, poolclass=NullPool)
    try:
        assert_database_matches_migrations(engine)
    finally:
        engine.dispose()


@pytest.mark.integration
def test_full_round_trip():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            downgrade(engine=engine)
            upgrade(engine=engine)
            assert_database_matches_migrations(engine)
        finally:
            engine.dispose()


@pytest.mark.integration
def test_upgrade_twice_is_a_no_op():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            first = current(engine=engine)
            upgrade(engine=engine)
            assert current(engine=engine) == first
            assert_database_matches_migrations(engine)
        finally:
            engine.dispose()


@pytest.mark.integration
def test_inventory_check_catches_a_stray_table():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            _execute(engine, "CREATE TABLE identity.stray (id int)")
            found = _all_checks(engine)
            assert any("identity.stray" in v for v in found["inventory"])
            assert all(not v for k, v in found.items() if k != "inventory"), found
        finally:
            engine.dispose()


@pytest.mark.integration
def test_foreign_key_check_catches_a_cross_schema_key():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            _execute(engine, "ALTER TABLE proc_contracts.lifecycle_events ADD CONSTRAINT stray_fk "
                             "FOREIGN KEY (lot_id) REFERENCES kernel.alembic_version (version_num)")
            found = _all_checks(engine)
            assert not found["inventory"]
            assert any("stray_fk" in v for v in found["fk"])
            assert all(not v for k, v in found.items() if k != "fk"), found
        finally:
            engine.dispose()


@pytest.mark.integration
def test_view_check_catches_a_cross_schema_view():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            _execute(engine, "CREATE VIEW proc_contracts.v AS SELECT id FROM proc_contracts.tender_lots")
            _execute(engine, "CREATE VIEW audit.reads_contracts AS SELECT id FROM proc_contracts.tender_lots")
            declared = EXPECTED_RELATIONS | {
                "audit": EXPECTED_RELATIONS["audit"] | {"reads_contracts"},
                "proc_contracts": EXPECTED_RELATIONS["proc_contracts"] | {"v"},
            }
            with engine.connect() as conn:
                assert inventory_differences(conn, expected=declared) == []
                found = cross_schema_views(conn)
                assert any("audit.reads_contracts" in v for v in found)
                assert not any("proc_contracts.v " in v for v in found)  # same-schema view is fine
                assert schema_differences(conn) == [] and cross_schema_foreign_keys(conn) == []
        finally:
            engine.dispose()


def _create_extension(engine: Engine) -> None:
    try:
        _execute(engine, "CREATE EXTENSION IF NOT EXISTS pg_trgm")
    except Exception as exc:  # extension not shipped in this image
        pytest.skip(f"pg_trgm not available: {type(exc).__name__}")


_WIRING_CASES = {
    "stray_table": (lambda e: _execute(e, "CREATE TABLE identity.stray (id int)"),
                    "unexpected relation identity.stray"),
    "cross_schema_fk": (lambda e: _execute(
        e, "ALTER TABLE proc_contracts.lifecycle_events ADD CONSTRAINT stray_fk "
           "FOREIGN KEY (lot_id) REFERENCES kernel.alembic_version (version_num)"),
        "foreign key stray_fk crosses schemas"),
    "cross_schema_view": (lambda e: _execute(
        e, "CREATE VIEW audit.reads_contracts AS SELECT id FROM proc_contracts.tender_lots"),
        "view audit.reads_contracts reads proc_contracts.tender_lots"),
    "extra_schema": (lambda e: _execute(e, "CREATE SCHEMA stray_schema"),
                     "schema stray_schema exists but no migration owner creates it"),
    "extra_extension": (_create_extension, "unexpected extension pg_trgm"),
    "revision": (lambda e: _execute(e, "UPDATE identity.alembic_version SET version_num = 'not_the_head'"),
                 "identity: at not_the_head, head is"),
}


@pytest.mark.integration
@pytest.mark.parametrize("case", sorted(_WIRING_CASES))
def test_helper_fails_on_each_single_violation(case):
    """assert_database_matches_migrations itself must run every check (pins the wiring)."""
    _skip_without_db()
    introduce, message = _WIRING_CASES[case]
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            assert_database_matches_migrations(engine)  # clean before the violation
            introduce(engine)
            with pytest.raises(AssertionError) as raised:
                assert_database_matches_migrations(engine)
            assert message in str(raised.value)
        finally:
            engine.dispose()
