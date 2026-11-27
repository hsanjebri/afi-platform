import pytest

from modules.proc_legal import contract
from modules.proc_legal.contract import *  # noqa: F403


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "proc_legal" and h.status == "stub" and h.db_schema == 'proc_legal'
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


def test_planned_function_not_built_yet():
    with pytest.raises(NotImplementedError):
        contract.search("art. 50")
