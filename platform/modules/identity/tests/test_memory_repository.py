import pytest

from modules.identity.adapters.memory import MemoryRepository
from modules.identity.tests.repository_contract import RepositoryContract


class TestMemoryRepository(RepositoryContract):
    @pytest.fixture
    def repo(self):
        return MemoryRepository()

    @pytest.fixture
    def empty_repo(self):
        return MemoryRepository()

    def stored_user_count(self, repo):
        return len(repo._users)
