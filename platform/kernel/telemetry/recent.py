"""Recent contract calls per module, kept in memory for the admin pages: bounded fields only."""
import threading
from collections import deque
from datetime import datetime
from math import ceil
from typing import Literal

from pydantic import BaseModel, ConfigDict

WINDOW = 200

_lock = threading.Lock()
_calls: dict[str, deque[tuple[int, "ContractCall"]]] = {}
_sequence = 0


class ContractCall(BaseModel):
    model_config = ConfigDict(frozen=True)

    module: str
    operation: str
    outcome: Literal["ok", "error", "cancelled"]
    error_type: str | None = None
    duration_ms: float
    ended_at: datetime
    request_id: str | None = None
    trace_id: str | None = None


class ModuleStats(BaseModel):
    model_config = ConfigDict(frozen=True)

    module: str
    calls: int
    errors: int
    p95_ms: float | None
    window: int


def record_call(call: ContractCall) -> None:
    global _sequence
    with _lock:
        _sequence += 1
        _calls.setdefault(call.module, deque(maxlen=WINDOW)).append((_sequence, call))


def recent_calls(module: str | None = None, limit: int = 50) -> list[ContractCall]:
    limit = max(1, min(limit, WINDOW))
    with _lock:
        windows = list(_calls.values()) if module is None else [_calls.get(module, deque())]
        entries = [entry for window in windows for entry in window]
    entries.sort(key=lambda entry: entry[0], reverse=True)  # arrival order, newest first
    return [call for _, call in entries[:limit]]


def module_stats(module: str) -> ModuleStats:
    with _lock:
        window = [call for _, call in _calls.get(module, ())]
    durations = sorted(call.duration_ms for call in window)
    p95 = durations[ceil(0.95 * len(durations)) - 1] if durations else None
    errors = sum(1 for call in window if call.outcome == "error")
    return ModuleStats(module=module, calls=len(window), errors=errors, p95_ms=p95, window=WINDOW)


def traced_modules() -> list[str]:
    with _lock:
        return sorted(_calls)


def clear_recent_calls() -> None:
    with _lock:
        _calls.clear()
