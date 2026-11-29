"""The shared store cases against the memory adapter, plus the factory."""
import pytest

from modules.dalila_learning import store as store_module
from modules.dalila_learning.settings import get_dalila_learning_settings
from modules.dalila_learning.store import MemoryLearningStore
from modules.dalila_learning.tests.store_cases import ALL_CASES


@pytest.mark.parametrize("case", ALL_CASES, ids=lambda case: case.__name__)
def test_memory_store(case):
    case(MemoryLearningStore())


def test_factory_returns_the_memory_store_and_reset_empties_it(monkeypatch):
    monkeypatch.setenv("DALILA_LEARNING_STORE", "memory")
    get_dalila_learning_settings.cache_clear()
    try:
        first = store_module.store()
        assert store_module.store() is first
        store_module.reset()
        assert store_module.store() is not first
    finally:
        get_dalila_learning_settings.cache_clear()
