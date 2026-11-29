from kernel.telemetry import WINDOW
from modules.admin_console import contract

from .admin_helpers import TARGET, clean_state, seed  # noqa: F401


def _row(module=TARGET):
    return next(r for r in contract.list_modules().rows if r.module == module)


def test_empty_window_has_no_p95(clean_state):
    row = _row()
    assert (row.calls, row.errors, row.p95_ms, row.window) == (0, 0, None, WINDOW)


def test_single_call(clean_state):
    seed(ok=1, duration=12.5)
    row = _row()
    assert (row.calls, row.errors, row.p95_ms, row.status) == (1, 0, 12.5, "healthy")


def test_window_of_200_then_201_keeps_last_200(clean_state):
    seed(ok=WINDOW)
    assert _row().calls == WINDOW
    seed(ok=1)
    assert _row().calls == WINDOW


def test_cancelled_is_not_an_error(clean_state):
    seed(ok=2, cancelled=4)
    row = _row()
    assert (row.calls, row.errors, row.status) == (6, 0, "healthy")
