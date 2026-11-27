"""Test defaults: pinned date, JSON source (no Docker needed).
Tests marked `afi_data` need AFI's confidential files (not in git) and are skipped without them."""
import os

import pytest

os.environ.setdefault("AS_OF", "2026-11-27")
os.environ.setdefault("RASSED_TENDER_SOURCE", "json")
# the suite never attaches the global bus to a shared stream; Redis tests build their own transport and pass
# EVENTS_TRANSPORT=redis to child processes explicitly
os.environ["EVENTS_TRANSPORT"] = "memory"


def afi_data_present() -> bool:
    from kernel.config import get_settings
    clean = get_settings().clean_dir
    return (clean / "tenders_2026.json").exists() and (clean / "plan_2026.json").exists()


def pytest_collection_modifyitems(config, items):
    if afi_data_present():
        return
    skip = pytest.mark.skip(reason="AFI data absent (data/rassed/clean is shared outside git)")
    for item in items:
        if "afi_data" in item.keywords:
            item.add_marker(skip)


_migrated = False


@pytest.fixture(autouse=True)
def _migrated_database(request):
    """Integration tests that use the configured database find their tables: upgrade it once per session.

    Forward-only (`upgrade` adds, never drops). Tests that use `temporary_database()` are unaffected.
    `kernel` is imported here so that collection never needs a database.
    """
    global _migrated
    if "integration" in request.keywords and not _migrated:
        from kernel.db import db_available
        if db_available():
            from kernel.migrations import upgrade
            upgrade()
            _migrated = True
    yield
