"""admin_console implementation: registry rows, the failing rule and the runtime log level."""
from kernel.health import ModuleHealth
from kernel.telemetry import (
    WINDOW,
    LogLevel,
    get_logger,
    module_log_level,
    module_stats,
    recent_calls,
    set_module_log_level as set_kernel_log_level,
)

from modules.admin_console.contract import (
    ERROR_RATE_THRESHOLD,
    MIN_CALLS,
    ContractCallView,
    ModuleAdminDetail,
    ModuleAdminList,
    ModuleAdminRow,
    ModuleStatus,
    UnknownModule,
)
from modules.admin_console.registry import MODULE_NAMES

logger = get_logger("admin_console")

STATUS_ORDER: dict[ModuleStatus, int] = {"failing": 0, "degraded": 1, "unknown": 2, "healthy": 3}


def status_of(calls: int, errors: int) -> ModuleStatus:
    """The coded rule: no call is unknown; failing needs enough calls and half of them in error."""
    if calls == 0:
        return "unknown"
    if calls >= MIN_CALLS and errors / calls >= ERROR_RATE_THRESHOLD:
        return "failing"
    if errors > 0:
        return "degraded"
    return "healthy"


def _row(module: str) -> ModuleAdminRow:
    stats = module_stats(module)
    return ModuleAdminRow(
        module=module,
        calls=stats.calls,
        errors=stats.errors,
        p95_ms=stats.p95_ms,
        window=stats.window,
        log_level=module_log_level(module),
        status=status_of(stats.calls, stats.errors),
    )


def _checked(module: str) -> str:
    if module not in MODULE_NAMES:
        raise UnknownModule("unknown module")
    return module


def list_modules() -> ModuleAdminList:
    rows = [_row(module) for module in MODULE_NAMES]
    rows.sort(key=lambda row: (STATUS_ORDER[row.status], row.module))
    return ModuleAdminList(rows=rows)


def module_detail(module: str, limit: int = 50) -> ModuleAdminDetail:
    _checked(module)
    calls = recent_calls(module, limit=limit)
    return ModuleAdminDetail(
        row=_row(module),
        recent=[ContractCallView(**call.model_dump()) for call in calls],
    )


def set_log_level(module: str, level: LogLevel) -> ModuleAdminRow:
    _checked(module)
    set_kernel_log_level(module, level)
    logger.info("admin log level changed module=%s level=%s", module, level)
    return _row(module)


def health() -> ModuleHealth:
    return ModuleHealth(
        module="admin_console",
        status="ok",
        db_schema=None,
        details={"scope": "api_process", "window": WINDOW},
    )

