import pytest

from modules.dalila_learning import store


@pytest.fixture(autouse=True)
def _fresh_store():
    store.reset()
    yield
    store.reset()
