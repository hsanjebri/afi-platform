import pytest

from modules.identity.adapters.memory import MemoryRepository
from modules.identity.tests.repository_contract import RepositoryContract


class TestMemoryRepository(RepositoryContract):
    @pytest.fixture
    def repo(self):
        return MemoryRepository()
