import pytest

from modules.identity import contract
from modules.identity.contract import *  # noqa: F403


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "identity" and h.status == "stub" and h.db_schema == 'identity'
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


def test_planned_function_not_built_yet():
    with pytest.raises(NotImplementedError):
        contract.authenticate("t")
