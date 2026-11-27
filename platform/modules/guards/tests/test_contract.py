import pytest

from modules.guards import contract
from modules.guards.contract import *  # noqa: F403


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "guards" and h.status == "stub" and h.db_schema == None
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


def test_planned_function_not_built_yet():
    with pytest.raises(NotImplementedError):
        contract.redact_personal_data("x")
