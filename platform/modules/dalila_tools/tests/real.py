"""Helpers of the `dalila_dump` checks on the real import (not a test file, no SQL here).

A test module using them sets `pytestmark = REAL` (or the marker on each test) so the skip gate accepts a clean skip.
"""
import pytest

from kernel.db import db_available
from modules.dalila_data import contract as data
from modules.dalila_data.contract import ImportReport

REAL = pytest.mark.dalila_dump


def require_real_import() -> ImportReport:
    """The last import report of the configured database; skips with a reason when there is none."""
    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    try:
        report = data.last_import()
    except RuntimeError:
        pytest.skip("dalila_data is not migrated in the configured database")
    if report is None:
        pytest.skip("no Dalila import in the configured database")
    return report


@pytest.fixture(scope="module")
def real_import() -> ImportReport:
    """Module-scoped fixture form of `require_real_import`; import it into a test module to use it."""
    return require_real_import()
