"""Authenticating an integrator key: the valid key, and one indistinguishable refusal for every other case."""
import pytest

from modules.identity import contract
from modules.identity.adapters.memory import MemoryRepository
from modules.identity.contract import IntegratorPolicy, NotAuthenticated


@pytest.fixture
def repo() -> MemoryRepository:
    return MemoryRepository()


@pytest.fixture
def issued(repo):
    return contract.issue_api_key("Integrator", IntegratorPolicy(domains=["integrator.example"]),
                                  issued_by="admin", repo=repo)


def refusal(repo, key) -> str:
    with pytest.raises(NotAuthenticated) as caught:
        contract.authenticate_api_key(key, repo=repo)
    return str(caught.value)


def test_a_valid_key_resolves_to_its_client(repo, issued):
    client = contract.authenticate_api_key(issued.key, repo=repo)
    assert client == issued.client
    assert client.policy.domains == ["integrator.example"]


@pytest.mark.parametrize("key", [None, "", "   ", "secret", "dik_", "dik_nothex_secret", "Bearer abc"])
def test_malformed_keys_share_the_same_refusal(repo, issued, key):
    message = refusal(repo, key)
    assert message == "Clé d'intégrateur invalide."
    assert not key or key not in message


def test_unknown_id_and_wrong_secret_have_the_same_message(repo, issued):
    unknown_id = "dik_" + "0" * 12 + "_" + issued.key.split("_", 2)[2]
    wrong_secret = "dik_" + issued.client.id + "_" + "A" * 43
    assert refusal(repo, unknown_id) == refusal(repo, wrong_secret) == "Clé d'intégrateur invalide."
    assert refusal(repo, wrong_secret) == refusal(repo, issued.key[:-2] + "zz")


def test_a_revoked_key_is_refused(repo, issued):
    contract.revoke_api_key(issued.client.id, revoked_by="admin", repo=repo)
    assert refusal(repo, issued.key) == "Clé d'intégrateur invalide."


def test_an_inactive_client_is_refused(repo, issued):
    record = repo.get_api_key(issued.client.id)
    repo.add_api_key(record.model_copy(update={"client": record.client.model_copy(update={"active": False})}))
    assert refusal(repo, issued.key) == "Clé d'intégrateur invalide."


def test_a_client_without_policy_fails_closed(repo, issued):
    record = repo.get_api_key(issued.client.id)
    repo.add_api_key(record.model_copy(update={"client": record.client.model_copy(update={"policy": None})}))
    assert refusal(repo, issued.key) == "Clé d'intégrateur invalide."
