from modules.admin_console import contract
from modules.admin_console.registry import MODULE_NAMES

from .admin_helpers import clean_state  # noqa: F401


def test_every_registered_module_is_listed_even_without_calls(clean_state):
    rows = contract.list_modules().rows
    assert [r.module for r in rows] == sorted(MODULE_NAMES)  # all unknown, so by name
    assert {r.status for r in rows} == {"unknown"}
    assert all(r.calls == 0 and r.p95_ms is None for r in rows)


def test_unknown_is_never_healthy(clean_state):
    assert all(r.status != "healthy" for r in contract.list_modules().rows)


def test_scope_is_the_api_process(clean_state):
    assert contract.list_modules().scope == "api_process"


def test_sort_failing_degraded_unknown_healthy_then_name(clean_state):
    from .admin_helpers import seed
    seed("proc_or", ok=1)  # healthy
    seed("proc_legal", ok=3, errors=3)  # failing
    seed("proc_rules", ok=3, errors=1)  # degraded
    seed("agent", errors=5)  # failing
    order = [(r.status, r.module) for r in contract.list_modules().rows]
    assert order[:3] == [("failing", "agent"), ("failing", "proc_legal"), ("degraded", "proc_rules")]
    assert order[-1] == ("healthy", "proc_or")
    assert {s for s, _ in order[3:-1]} == {"unknown"}
