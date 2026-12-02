"""Test defaults: pinned date, JSON source (no Docker needed), a generated synthetic data set.

The session generates an invented, AFI-shaped data set in a fresh temporary folder and points RASSED_DATA_DIR at
it, so every test that reads data through the settings reads the same deterministic set on every machine; nothing
is written into the repository's own data/rassed. The real settings are captured first and exposed by the
`afi_real_data` fixture. Tests marked `afi_data` are the real-data-only checks: they need AFI's confidential
files (not in git) and are skipped without them. The skip gate (kernel.pytest_skip_gate) fails the session on
any other skip when AFI_TESTS_FORBID_SKIPS=1."""
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path

# nothing may import a module before this: every contract is traced as it loads, as in production
from kernel.telemetry import install_contract_tracing

install_contract_tracing()

import pytest  # noqa: E402

from kernel.telemetry import tracing as _tracing  # noqa: E402
from kernel.telemetry.testing import preserved_logging  # noqa: E402

pytest_plugins = ["kernel.pytest_skip_gate"]

# the synthetic expectations depend on these two: a developer .env or a compose env_file must not change them
os.environ["AS_OF"] = "2026-11-27"
os.environ["RASSED_TENDER_SOURCE"] = "json"
# the suite never attaches the global bus to a shared stream; Redis tests build their own transport and pass
# EVENTS_TRANSPORT=redis to child processes explicitly
os.environ["EVENTS_TRANSPORT"] = "memory"
# the suite never writes audit entries to a shared database
os.environ["AUDIT_STORE"] = "memory"
# nor drafts of the trust gate
os.environ["DRAFTS_STORE"] = "memory"
# nor recorded delivery dates
os.environ["EXECUTION_STORE"] = "memory"
# nor the legal corpus
os.environ["LEGAL_STORE"] = "memory"
# nor rule confirmations
os.environ["RULES_STORE"] = "memory"
# nor the regulatory watch items, and the watch never reads the portal during the suite
os.environ["WATCH_STORE"] = "memory"
os.environ["WATCH_ENABLED"] = "false"
# no summary call in the suite: tests exercising summaries set WATCH_MAX_SUMMARIES themselves
os.environ["WATCH_MAX_SUMMARIES"] = "0"
# nor web sources of the reader
os.environ["DALILA_SOURCES_STORE"] = "memory"
# nor activity rows of the zone specifications
os.environ["DALILA_ACTIVITIES_STORE"] = "memory"
# the suite never sends a real Telegram message, whatever a developer .env holds
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_CHAT_IDS"] = ""
# nor a real e-mail over SMTP, whatever a developer .env holds
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USER"] = ""
# the suite never writes to a shared Fuseki
os.environ["DALILA_ONTOLOGY_STORE"] = "memory"
# nor conversation memory
os.environ["CONVERSATION_STORE"] = "memory"
# nor recorded calls (#21): the recorder keeps them in memory in the suite
os.environ["INFERENCE_RECORDING_STORE"] = "memory"
# nor Dalila's dialogue memory
os.environ["DALILA_CONVERSATION_STORE"] = "memory"
# nor Dalila's learning store
os.environ["DALILA_LEARNING_STORE"] = "memory"

_DEFAULT_TELEMETRY = _tracing.get_state()
_REAL_SETTINGS = pytest.StashKey[object]()
_SYNTHETIC_DIR = pytest.StashKey[Path]()


def pytest_configure(config):
    from kernel.config import RassedSettings, get_settings
    from modules.proc_importers.contract import write_synthetic_dataset
    config.stash[_REAL_SETTINGS] = RassedSettings()  # before any override
    path = Path(tempfile.mkdtemp(prefix="afi-synthetic-"))
    config.stash[_SYNTHETIC_DIR] = path
    os.environ["RASSED_DATA_DIR"] = str(path)
    get_settings.cache_clear()
    write_synthetic_dataset(path, date(2026, 11, 27))


def pytest_unconfigure(config):
    path = config.stash.get(_SYNTHETIC_DIR, None)
    if path is not None:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(scope="session")
def afi_real_data(request):
    """The RassedSettings captured before the override: `raw_dir` and `clean_dir` of AFI's real folder."""
    return request.config.stash[_REAL_SETTINGS]


def afi_data_present(config) -> bool:
    clean = config.stash[_REAL_SETTINGS].clean_dir
    return (clean / "tenders_2026.json").exists() and (clean / "plan_2026.json").exists()


def pytest_report_header(config):
    real = "present" if afi_data_present(config) else "absent"
    return f"synthetic data: {config.stash[_SYNTHETIC_DIR]} (real AFI data {real})"


def pytest_collection_modifyitems(config, items):
    if afi_data_present(config):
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


@pytest.fixture(autouse=True)
def _fresh_audit_store():
    """Every test starts from an empty audit store: repositories number their history from 1 in each test, so a
    stale dedupe key from an earlier test would otherwise mask a missing entry."""
    from modules.audit import service
    service._reset_memory_store()
    yield


@pytest.fixture(autouse=True)
def _fresh_rule_confirmations():
    """Every test starts without rule confirmations: ids restart from 1 and no confirmation leaks between tests."""
    from modules.proc_rules import confirmations
    confirmations._reset_memory_store()
    from modules.proc_rules import decisions
    decisions._reset_memory_store()
    yield


@pytest.fixture(autouse=True)
def _fresh_legal_notes():
    """Every test starts without internal notes or amendment links: ids restart from 1."""
    from modules.proc_legal import notes
    notes._reset_memory_store()
    yield


@pytest.fixture(autouse=True)
def _fresh_conversation_store():
    """Every test starts without conversation memory: no state leaks between tests."""
    from modules.proc_conversation import service
    service._reset_memory_store()
    yield


@pytest.fixture(autouse=True)
def _preserved_telemetry():
    """Logging handlers and the kernel providers are put back after each test: the default has no exporter."""
    with preserved_logging():
        yield
    _tracing._install(_DEFAULT_TELEMETRY, shut_previous=False)
