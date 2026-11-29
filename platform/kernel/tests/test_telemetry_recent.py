import threading
from datetime import UTC, datetime

import pytest

from kernel.telemetry.recent import (
    WINDOW,
    ContractCall,
    clear_recent_calls,
    module_stats,
    recent_calls,
    record_call,
    traced_modules,
)


@pytest.fixture(autouse=True)
def _clean():
    clear_recent_calls()
    yield
    clear_recent_calls()


def _call(module="demo", duration=1.0, outcome="ok", operation="op"):
    return ContractCall(
        module=module,
        operation=operation,
        outcome=outcome,
        error_type="ValueError" if outcome == "error" else None,
        duration_ms=duration,
        ended_at=datetime.now(UTC),
    )


def test_p95_empty_is_none():
    stats = module_stats("demo")
    assert (stats.calls, stats.errors, stats.p95_ms, stats.window) == (0, 0, None, WINDOW)


def test_p95_single_call():
    record_call(_call(duration=7.5))
    assert module_stats("demo").p95_ms == 7.5


def test_p95_twenty_calls_is_nineteenth():
    for d in range(20, 0, -1):
        record_call(_call(duration=float(d)))
    assert module_stats("demo").p95_ms == 19.0


def test_p95_hundred_calls():
    for d in range(1, 101):
        record_call(_call(duration=float(d)))
    assert module_stats("demo").p95_ms == 95.0


def test_window_evicts_oldest_at_201():
    for d in range(1, WINDOW + 2):
        record_call(_call(duration=float(d), operation=f"op{d}"))
    stats = module_stats("demo")
    assert stats.calls == WINDOW
    ops = [c.operation for c in recent_calls("demo", limit=WINDOW)]
    assert "op1" not in ops and ops[0] == f"op{WINDOW + 1}" and ops[-1] == "op2"


def test_errors_counted_in_window():
    record_call(_call(outcome="error"))
    record_call(_call(outcome="cancelled"))
    record_call(_call())
    stats = module_stats("demo")
    assert (stats.calls, stats.errors) == (3, 1)


def test_recent_calls_newest_first_and_limit_clamped():
    for i in range(WINDOW + 5):
        record_call(_call(operation=f"op{i}"))
    record_call(_call(module="other", operation="last"))
    assert recent_calls()[0].operation == "last"
    assert recent_calls("demo")[0].operation == f"op{WINDOW + 4}"
    assert len(recent_calls("demo", limit=0)) == 1
    assert len(recent_calls("demo", limit=1)) == 1
    assert len(recent_calls("demo", limit=WINDOW)) == WINDOW
    assert len(recent_calls("demo", limit=500)) == WINDOW
    assert recent_calls("absent") == []
    assert traced_modules() == ["demo", "other"]


def test_thread_safety_smoke():
    def work():
        for _ in range(100):
            record_call(_call())

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert module_stats("demo").calls == WINDOW
    assert len(recent_calls("demo", limit=WINDOW)) == WINDOW
