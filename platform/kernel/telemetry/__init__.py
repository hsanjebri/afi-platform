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
from kernel.telemetry.logs import JsonFormatter, configure_logging, get_logger, timed
from kernel.telemetry.tracing import (
    bounded_method,
    bounded_name,
    configure_telemetry,
    operation_span,
    record_measure,
    shutdown_telemetry,
)

__all__ = [
    "MINTED_ID_PATTERN",
    "JsonFormatter",
    "bounded_method",
    "bounded_name",
    "capture",
    "clean_carrier",
    "configure_logging",
    "configure_telemetry",
    "current_ids",
    "current_request_id",
    "get_logger",
    "new_request_id",
    "operation_span",
    "record_measure",
    "request_scope",
    "restored",
    "shutdown_telemetry",
    "timed",
]
