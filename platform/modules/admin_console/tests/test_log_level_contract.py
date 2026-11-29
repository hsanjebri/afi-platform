import logging

import pytest

from modules.admin_console import contract

from .admin_helpers import NEIGHBOUR, TARGET, clean_state  # noqa: F401


def test_changes_one_module_not_its_neighbour(clean_state):
    before = contract.module_detail(NEIGHBOUR).row.log_level
    row = contract.set_log_level(TARGET, "DEBUG")
    assert row.log_level == "DEBUG"
    assert logging.getLogger(f"modules.{TARGET}").level == logging.DEBUG
    assert logging.getLogger(f"afi.{TARGET}").level == logging.DEBUG
    assert contract.module_detail(NEIGHBOUR).row.log_level == before


@pytest.mark.parametrize("level", ["CRITICAL", "debug", ""])
def test_invalid_levels_are_rejected(clean_state, level):
    with pytest.raises(ValueError):
        contract.set_log_level(TARGET, level)


def test_health_is_ok():
    assert contract.health().status == "ok"
