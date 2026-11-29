"""admin_console: per-module admin view of contract calls, errors, p95 latency and the runtime log level.

Figures come from `kernel.telemetry.recent` (bounded fields, in-memory window of the API process). The status
is computed here by code; no model decides whether a module is failing.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from kernel.health import ModuleHealth
from kernel.telemetry import LogLevel

# the status rule, tested at its boundaries: a handful of calls is never enough to call a module failing
MIN_CALLS = 5
ERROR_RATE_THRESHOLD = 0.5

ModuleStatus = Literal["unknown", "healthy", "degraded", "failing"]
Outcome = Literal["ok", "error", "cancelled"]


class UnknownModule(ValueError):
    """The requested module is not in the registry."""


class ContractCallView(BaseModel):
    """One recorded contract call: bounded fields only, never arguments, results or exception text."""

    model_config = ConfigDict(frozen=True)

    module: str
    operation: str
    outcome: Outcome
    error_type: str | None = None
    duration_ms: float
    ended_at: datetime
    request_id: str | None = None
    trace_id: str | None = None


class ModuleAdminRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    module: str
    calls: int
    errors: int
    p95_ms: float | None
    window: int
    log_level: LogLevel
    status: ModuleStatus


class ModuleAdminDetail(BaseModel):
    model_config = ConfigDict(frozen=True)

    row: ModuleAdminRow
    recent: list[ContractCallView]


class ModuleAdminList(BaseModel):
    model_config = ConfigDict(frozen=True)

    scope: Literal["api_process"] = "api_process"
    rows: list[ModuleAdminRow]


def list_modules() -> ModuleAdminList:
    """Every registered module, failing first, then degraded, unknown and healthy, each group by name."""
    from modules.admin_console import service
    return service.list_modules()


def module_detail(module: str, limit: int = 50) -> ModuleAdminDetail:
    """One module's row and its last calls; `UnknownModule` outside the registry, limit bounded by the kernel."""
    from modules.admin_console import service
    return service.module_detail(module, limit)


def set_log_level(module: str, level: LogLevel) -> ModuleAdminRow:
    """Change the effective log level of `modules.<module>` and `afi.<module>`; a human action only."""
    from modules.admin_console import service
    return service.set_log_level(module, level)


def health() -> ModuleHealth:
    from modules.admin_console import service
    return service.health()
