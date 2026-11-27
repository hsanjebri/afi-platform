import pytest

from modules.retrieval import contract
from modules.retrieval.contract import *  # noqa: F403


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "retrieval" and h.status == "stub" and h.db_schema == 'retrieval'
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


def test_planned_function_not_built_yet():
    with pytest.raises(NotImplementedError):
        contract.search("q", "proc_legal")
