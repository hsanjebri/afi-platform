import pytest

from modules.audit import contract
from modules.audit.contract import *  # noqa: F403


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "audit" and h.status == "stub" and h.db_schema == 'audit'
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


def test_planned_function_not_built_yet():
    with pytest.raises(NotImplementedError):
        contract.list_events()
