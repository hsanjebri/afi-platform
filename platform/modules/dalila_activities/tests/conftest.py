import pytest

from modules.dalila_activities import service


@pytest.fixture(autouse=True)
def _fresh_module_state():
    service._reset_for_tests()
    yield
    service._reset_for_tests()
