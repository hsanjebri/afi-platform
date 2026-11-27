from pathlib import Path
from typing import get_args

import pytest
import sqlalchemy

from kernel.db import db_available
from kernel.testing import guarded_engine, temporary_database
from modules.proc_contracts.adapters import sql as sql_module
from modules.proc_contracts.adapters.sql import SchemaNotMigrated, SqlRepository
from modules.proc_contracts.contract import SCHEMA, TenderStatus
from modules.proc_contracts.tests.helpers import lot


def _assert_nothing_created(engine) -> None:
    insp = sqlalchemy.inspect(engine)
    assert insp.get_table_names(schema=SCHEMA) == []
    assert SCHEMA not in insp.get_schema_names()


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_adapter_does_not_create_tables():
    one = lot(1, get_args(TenderStatus)[0], opening=-10)
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            with pytest.raises(SchemaNotMigrated, match="kernel.migrations upgrade"):
                SqlRepository(engine).replace_all([one], [])
            _assert_nothing_created(engine)
        finally:
            engine.dispose()


@pytest.mark.integration
@pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")
def test_reads_on_unmigrated_database_raise_schema_not_migrated():
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            repo = SqlRepository(engine)
            for read in (repo.list_lots, repo.list_plan, repo.list_events):
                with pytest.raises(SchemaNotMigrated):
                    read()
            _assert_nothing_created(engine)
        finally:
            engine.dispose()


def test_no_runtime_ddl_in_adapter():
    source = Path(sql_module.__file__).read_text(encoding="utf-8")
    assert "create_all" not in source
    assert "ensure_schema" not in source
