"""Checks the import really done on the configured database (read only). Skips cleanly when there is none."""
import pytest
from sqlalchemy import text

from kernel.db import db_available, get_engine
from modules.dalila_data import contract
from modules.dalila_data.build import content_digest
from modules.dalila_data.contract import EXPOSED_TABLES

pytestmark = pytest.mark.dalila_dump


@pytest.fixture(scope="module")
def report():
    """The last import report of the configured database; skips when unreachable, unmigrated or never imported."""
    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    with get_engine().connect() as conn:
        if conn.execute(text("SELECT to_regclass('dalila_data.import_runs')")).scalar_one() is None:
            pytest.skip("dalila_data is not migrated in the configured database")
    found = contract.last_import()
    if found is None:
        pytest.skip("no Dalila import in the configured database")
    return found


def test_stored_digest_matches_the_tables(report):
    with get_engine().connect() as conn:
        assert content_digest(conn) == report.content_sha256


def test_report_counts_every_exposed_table(report):
    assert EXPOSED_TABLES <= set(report.rows)
    assert all(isinstance(count, int) and count >= 0 for count in report.rows.values())


def test_some_lot_outline_is_readable(report):
    with get_engine().connect() as conn:
        ok = conn.execute(text("SELECT count(*) FROM dalila_data.lot_footprints WHERE footprint_status = 'ok'")).scalar_one()
    assert ok >= 1


def test_prints_counts(report, capsys):
    with capsys.disabled():
        for table, count in report.rows.items():
            print(f"rows {table} {count}")
        for kind, count in report.issues.items():
            print(f"issue {kind} {count}")
