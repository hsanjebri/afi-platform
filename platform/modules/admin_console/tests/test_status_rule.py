import pytest

from modules.admin_console.contract import ERROR_RATE_THRESHOLD, MIN_CALLS
from modules.admin_console.service import status_of


def test_constants_are_the_documented_ones():
    assert (MIN_CALLS, ERROR_RATE_THRESHOLD) == (5, 0.5)


@pytest.mark.parametrize(
    ("calls", "errors", "expected"),
    [
        (0, 0, "unknown"),
        (4, 4, "degraded"),  # below MIN_CALLS: never failing
        (5, 2, "degraded"),  # 0.4
        (5, 3, "failing"),  # 0.6
        (10, 5, "failing"),  # exactly 0.5
        (10, 4, "degraded"),
        (10, 0, "healthy"),
        (1, 0, "healthy"),
        (1, 1, "degraded"),
        (5, 5, "failing"),  # exactly MIN_CALLS
    ],
)
def test_status_boundaries(calls, errors, expected):
    assert status_of(calls, errors) == expected
