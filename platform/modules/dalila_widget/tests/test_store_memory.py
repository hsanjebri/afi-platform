import pytest

from modules.dalila_widget.store import MemoryKeyStore
from modules.dalila_widget.tests.store_cases import ALL_CASES


@pytest.mark.parametrize("case", ALL_CASES, ids=lambda case: case.__name__)
def test_memory_store_case(case):
    case(MemoryKeyStore())


def test_every_case_is_listed():
    from modules.dalila_widget.tests import store_cases
    defined = {name for name in vars(store_cases) if name.startswith("case_")}
    assert defined == {case.__name__ for case in ALL_CASES}
