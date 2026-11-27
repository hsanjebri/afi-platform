import pytest

from modules.inference import contract
from modules.inference.contract import *  # noqa: F403


def test_health_reports_stub():
    h = contract.health()
    assert h.module == "inference" and h.status == "stub" and h.db_schema == 'inference'
    assert h.details["planned"] == contract.PLANNED
    for fn in contract.PLANNED:
        assert callable(getattr(contract, fn))


def test_planned_function_not_built_yet():
    with pytest.raises(NotImplementedError):
        contract.complete(CompletionRequest(task="t", messages=[Message(role="user", content="x")]))
