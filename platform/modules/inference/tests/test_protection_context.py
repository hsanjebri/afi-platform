"""Guard threads run under the caller's request id and trace, and carry nothing else."""
import contextvars

from kernel.telemetry import current_ids, current_request_id, request_scope
from kernel.telemetry.testing import captured_telemetry
from kernel.telemetry.tracing import operation_span
from modules.inference.protection import GuardRunner

_foreign: contextvars.ContextVar[str] = contextvars.ContextVar("foreign_marker", default="unset")


def _runner() -> GuardRunner:
    return GuardRunner(workers=1, timeout_s=5.0, breaker_s=1.0)


def test_guard_thread_sees_request_and_trace():
    runner = _runner()
    try:
        with captured_telemetry(), request_scope() as request_id, operation_span("caller"):
            ids = current_ids()
            seen = runner.run(lambda: (current_request_id(), current_ids(), _foreign.get()),
                              call_deadline=runner._clock() + 10)
        assert ids[0] is not None
        assert seen[0] == request_id
        assert seen[1] == ids
    finally:
        runner.close()


def test_guards_call_span_is_child():
    runner = _runner()

    def fn():
        with operation_span("guards child"):
            return current_ids()

    try:
        with captured_telemetry() as cap, operation_span("caller"):
            caller_ids = current_ids()
            child_ids = runner.run(fn, call_deadline=runner._clock() + 10)
        assert child_ids[0] == caller_ids[0]
        spans = {s.name: s for s in cap.spans()}
        assert format(spans["guards child"].parent.span_id, "016x") == caller_ids[1]
    finally:
        runner.close()


def test_guard_thread_does_not_see_other_context_variables():
    runner = _runner()
    token = _foreign.set("caller-value")
    try:
        seen = runner.run(_foreign.get, call_deadline=runner._clock() + 10)
    finally:
        _foreign.reset(token)
        runner.close()
    assert seen == "unset"
