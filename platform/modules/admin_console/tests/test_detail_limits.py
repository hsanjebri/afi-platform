import pytest

from modules.admin_console import contract

from .admin_helpers import TARGET, clean_state, seed  # noqa: F401


@pytest.mark.parametrize(("limit", "expected"), [(0, 1), (1, 1), (50, 50), (200, 200), (999, 200), (-5, 1)])
def test_limit_is_bounded_by_the_kernel(clean_state, limit, expected):
    seed(ok=250)
    assert len(contract.module_detail(TARGET, limit).recent) == expected


def test_newest_first_and_row_matches(clean_state):
    seed(ok=1)
    seed(errors=1)
    detail = contract.module_detail(TARGET)
    assert [c.outcome for c in detail.recent] == ["error", "ok"]
    assert (detail.row.calls, detail.row.errors) == (2, 1)
