"""Telemetry owned by the kernel. Spans carry bounded allowlisted values only (G2, G4).
Logs carry templates only, third-party records carry no text (G3); request ids are minted
by the server (G5); no OpenTelemetry global provider is ever set (G6)."""
from kernel.telemetry.context import (
    MINTED_ID_PATTERN,
    capture,
    clean_carrier,
    current_ids,
    current_request_id,
    new_request_id,
    request_scope,
    restored,
)
from kernel.telemetry.contracts import install_contract_tracing, trace_contract
from kernel.telemetry.logs import (
    LOG_LEVELS,
    JsonFormatter,
    LogLevel,
    configure_logging,
    get_logger,
    module_log_level,
    set_module_log_level,
    timed,
)
from kernel.telemetry.recent import (
    WINDOW,
    ContractCall,
    ModuleStats,
    clear_recent_calls,
    module_stats,
    recent_calls,
    traced_modules,
)
from kernel.telemetry.tracing import (
    bounded_method,
    bounded_name,
    configure_telemetry,
    operation_span,
    record_measure,
    shutdown_telemetry,
)

__all__ = [
    "LOG_LEVELS",
    "MINTED_ID_PATTERN",
    "WINDOW",
    "ContractCall",
    "JsonFormatter",
    "LogLevel",
    "ModuleStats",
    "bounded_method",
    "bounded_name",
    "capture",
    "clean_carrier",
    "clear_recent_calls",
    "configure_logging",
    "configure_telemetry",
    "current_ids",
    "current_request_id",
    "get_logger",
    "install_contract_tracing",
    "module_log_level",
    "module_stats",
    "new_request_id",
    "operation_span",
    "recent_calls",
    "record_measure",
    "request_scope",
    "restored",
    "set_module_log_level",
    "shutdown_telemetry",
    "timed",
    "trace_contract",
    "traced_modules",
]
