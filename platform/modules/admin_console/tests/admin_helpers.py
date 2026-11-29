"""Shared fixtures for the admin_console tests: seed the in-memory call window, restore log levels."""
import logging
from datetime import UTC, datetime

import pytest

from kernel.telemetry import clear_recent_calls
from kernel.telemetry import logs as logs_module
from kernel.telemetry.recent import ContractCall, record_call

TARGET = "proc_or"
NEIGHBOUR = "proc_legal"


def seed(module: str = TARGET, *, ok: int = 0, errors: int = 0, cancelled: int = 0, duration: float = 1.0) -> None:
    for outcome, count in (("ok", ok), ("error", errors), ("cancelled", cancelled)):
        for index in range(count):
            record_call(ContractCall(
                module=module,
                operation=f"op_{index}",
                outcome=outcome,
                error_type="ValueError" if outcome == "error" else None,
                duration_ms=duration,
                ended_at=datetime.now(UTC),
            ))


@pytest.fixture
def clean_state():
    clear_recent_calls()
    saved_overrides = dict(logs_module._level_overrides)
    names = [f"{ns}.{m}" for ns in ("modules", "afi") for m in (TARGET, NEIGHBOUR)]
    saved = {name: logging.getLogger(name).level for name in names}
    yield
    clear_recent_calls()
    logs_module._level_overrides.clear()
    logs_module._level_overrides.update(saved_overrides)
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)
