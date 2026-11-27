"""The proc_contracts baseline migration against the SQL adapter's table definitions (drift guard).

Limits: the comparison covers column names, types, nullability, primary key columns and indexed columns.
It does not compare index names, defaults, or constraints other than the primary key. Every test runs in
a registered temporary database through a guarded engine.
"""
from typing import get_args

import pytest
from sqlalchemy import Engine, MetaData, String, Table, inspect
from sqlalchemy.dialects import postgresql

from kernel.db import db_available, ensure_schema
from kernel.migrations import current, upgrade
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts.adapters import sql
from modules.proc_contracts.contract import SCHEMA, TenderStatus
from modules.proc_contracts.tests.helpers import lot

# PostgreSQL stores `float` as `double precision`: a pure dialect alias, the only normalisation.
_ALIASES = {"FLOAT": "DOUBLE PRECISION"}


def _type(column_type) -> str:
    compiled = str(column_type.compile(dialect=postgresql.dialect()))
    return _ALIASES.get(compiled, compiled)


def table_differences(engine: Engine, table: Table) -> list[str]:
    """Differences between the database and one declared table (empty when they agree)."""
    insp = inspect(engine)
    if not insp.has_table(table.name, schema=table.schema):
        return [f"{table.name}: missing in database"]
    out: list[str] = []
    reflected = {c["name"]: c for c in insp.get_columns(table.name, schema=table.schema)}
    declared = {c.name: c for c in table.columns}
    for name in sorted(reflected.keys() ^ declared.keys()):
        out.append(f"{table.name}.{name}: present on one side only")
    for name in sorted(reflected.keys() & declared.keys()):
        if _type(reflected[name]["type"]) != _type(declared[name].type):
            out.append(f"{table.name}.{name}: type {_type(reflected[name]['type'])} "
                       f"!= {_type(declared[name].type)}")
        if reflected[name]["nullable"] != declared[name].nullable:
            out.append(f"{table.name}.{name}: nullability differs")
    pk = insp.get_pk_constraint(table.name, schema=table.schema)["constrained_columns"]
    if set(pk) != {c.name for c in table.primary_key.columns}:
        out.append(f"{table.name}: primary key differs")
    indexed = {tuple(i["column_names"]) for i in insp.get_indexes(table.name, schema=table.schema)}
    if indexed != {tuple(c.name for c in i.columns) for i in table.indexes}:
        out.append(f"{table.name}: indexed columns differ")
    return out


def _skip_without_db():
    if not db_available():
        pytest.skip("PostgreSQL not reachable")


@pytest.mark.integration
def test_baseline_matches_adapter_tables():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            for table in sql.metadata.tables.values():
                assert table_differences(engine, table) == []
            declared = {t.name for t in sql.metadata.tables.values()}
            extra = set(inspect(engine).get_table_names(schema=SCHEMA)) - declared
            assert extra == {"alembic_version"}
        finally:
            engine.dispose()


@pytest.mark.integration
def test_drift_guard_reports_a_changed_length():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            copy = sql.plan_items.to_metadata(MetaData(schema=SCHEMA))
            copy.c.kind.type = String(32)
            found = table_differences(engine, copy)
            assert any("plan_items.kind" in d and "VARCHAR(16)" in d for d in found), found
        finally:
            engine.dispose()


@pytest.mark.integration
def test_baseline_adopts_runtime_created_tables():
    _skip_without_db()
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            ensure_schema(engine, SCHEMA)
            sql.metadata.create_all(engine)
            repo = sql.SqlRepository(engine)
            repo.replace_all([lot(1, get_args(TenderStatus)[0], opening=-10)], [])
            upgrade(engine=engine)
            assert current(engine=engine)[SCHEMA] == "proc_contracts_0001"
            assert [t.id for t in repo.list_lots()] == ["1"]
        finally:
            engine.dispose()
