"""Revoking a key: immediate, idempotent, one integrator at a time, and never the key in the trail."""
import pytest

from modules.audit import contract as audit
from modules.identity import contract
from modules.identity.adapters.memory import MemoryRepository
from modules.identity.contract import IntegratorPolicy, NotAuthenticated, UnknownApiKey


@pytest.fixture
def repo() -> MemoryRepository:
    return MemoryRepository()


def issue(repo, name: str):
    return contract.issue_api_key(name, IntegratorPolicy(domains=[f"{name.lower()}.example"]),
                                  issued_by="admin", repo=repo)


def test_revocation_is_immediate(repo):
    issued = issue(repo, "Alpha")
    assert contract.authenticate_api_key(issued.key, repo=repo).id == issued.client.id
    contract.revoke_api_key(issued.client.id, revoked_by="admin", repo=repo)
    with pytest.raises(NotAuthenticated):
        contract.authenticate_api_key(issued.key, repo=repo)
    record = repo.get_api_key(issued.client.id)
    assert record.revoked_at is not None and record.revoked_by == "admin"


def test_revocation_is_idempotent(repo):
    issued = issue(repo, "Alpha")
    contract.revoke_api_key(issued.client.id, revoked_by="admin", repo=repo)
    first = repo.get_api_key(issued.client.id)
    contract.revoke_api_key(issued.client.id, revoked_by="another-admin", repo=repo)
    assert repo.get_api_key(issued.client.id) == first  # neither the date nor the author changes


def test_two_integrators_are_independent(repo):
    alpha, beta = issue(repo, "Alpha"), issue(repo, "Beta")
    contract.revoke_api_key(alpha.client.id, revoked_by="admin", repo=repo)
    with pytest.raises(NotAuthenticated):
        contract.authenticate_api_key(alpha.key, repo=repo)
    assert contract.authenticate_api_key(beta.key, repo=repo).id == beta.client.id


def test_unknown_key_id_is_refused(repo):
    with pytest.raises(UnknownApiKey):
        contract.revoke_api_key("0" * 12, revoked_by="admin", repo=repo)


def test_the_audit_trail_never_holds_the_key(repo):
    issued = issue(repo, "Alpha")
    secret = issued.key.split("_", 2)[2]
    contract.revoke_api_key(issued.client.id, revoked_by="admin", repo=repo)
    events = audit.list_events(module="identity")
    actions = [event.action for event in events]
    assert "identity.api_key_issued" in actions and "identity.api_key_revoked" in actions
    trail = "".join(event.model_dump_json() for event in events)
    assert secret not in trail and issued.key not in trail
    assert issued.client.id in trail
