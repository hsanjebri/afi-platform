"""Test defaults: pinned date, JSON source (no Docker needed).
Tests marked `afi_data` need AFI's confidential files (not in git) and are skipped without them."""
import os

import pytest

os.environ.setdefault("RASSED_AS_OF", "2026-11-27")
os.environ.setdefault("RASSED_TENDER_SOURCE", "json")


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
