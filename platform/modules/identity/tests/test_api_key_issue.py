"""Issuing an integrator key: policy bounds, one-time secret, hash-only storage, no secret in logs or reprs."""
import logging
import re

import pytest
from pydantic import ValidationError

from modules.identity import contract, passwords
from modules.identity.adapters.memory import MemoryRepository
from modules.identity.contract import IntegratorPolicy

PREFIX_RE = re.compile(r"^dik_([0-9a-f]{12})_([A-Za-z0-9_-]{32,128})$")


@pytest.fixture
def repo() -> MemoryRepository:
    return MemoryRepository()


def policy(**kw) -> IntegratorPolicy:
    values = {"domains": ["integrator.example"]}
    values.update(kw)
    return IntegratorPolicy(**values)


def issue(repo, *, name="Integrator", pol=None):
    return contract.issue_api_key(name, pol or policy(), issued_by="admin", repo=repo)


def secret_of(key: str) -> str:
    prefix, _key_id, secret = key.split("_", 2)
    assert prefix == "dik"
    return secret


def test_issued_key_has_the_documented_shape(repo):
    issued = issue(repo)
    match = PREFIX_RE.match(issued.key)
    assert match and match.group(1) == issued.client.id
    assert len(match.group(2)) >= 43  # 32 random bytes, URL-safe
    assert issued.client.policy == policy()
    assert issued.client.scopes == ["conversation"]


def test_only_the_hash_is_stored(repo):
    issued = issue(repo)
    secret = secret_of(issued.key)
    record = repo.get_api_key(issued.client.id)
    assert record.secret_hash == passwords.hash_token(secret)
    dump = record.model_dump_json()
    assert secret not in dump and issued.key not in dump and record.secret_hash in dump


def test_the_key_is_not_replayed_by_repr_or_logs(repo, caplog):
    with caplog.at_level(logging.INFO):
        issued = issue(repo)
    secret = secret_of(issued.key)
    assert secret not in repr(issued) and issued.key not in repr(issued)
    assert secret not in caplog.text and issued.key not in caplog.text
    assert issued.client.id in caplog.text  # the id is auditable, the secret is not


def test_empty_domains_are_refused():
    with pytest.raises(ValidationError):
        IntegratorPolicy(domains=[])
    with pytest.raises(ValidationError):
        IntegratorPolicy(domains=["   "])


@pytest.mark.parametrize("rate,accepted", [(0, False), (1, True), (6000, True), (6001, False)])
def test_rate_per_minute_bounds(rate, accepted):
    if accepted:
        assert policy(rate_per_minute=rate).rate_per_minute == rate
    else:
        with pytest.raises(ValidationError):
            policy(rate_per_minute=rate)


def test_twenty_domains_are_accepted_and_twenty_one_refused():
    domains = [f"site{i}.example" for i in range(20)]
    assert len(policy(domains=domains).domains) == 20
    with pytest.raises(ValidationError):
        policy(domains=[f"site{i}.example" for i in range(21)])


def test_domains_are_normalised_and_duplicates_refused():
    assert policy(domains=["HTTPS://AFI.TN:443/path", "Example.COM."]).domains == ["afi.tn", "example.com"]
    with pytest.raises(ValidationError):
        policy(domains=["afi.tn", "AFI.TN"])
    with pytest.raises(ValidationError):
        policy(domains=["*.afi.tn"])
    with pytest.raises(ValidationError):
        policy(domains=["afi.tn@evil.example"])


def test_allow_no_origin_defaults_to_false_and_scopes_are_checked():
    assert policy().allow_no_origin is False
    assert policy(allow_no_origin=True).allow_no_origin is True
    assert policy(scopes=["conversation", "mcp"]).scopes == ["conversation", "mcp"]
    with pytest.raises(ValidationError):
        policy(scopes=[])
    with pytest.raises(ValidationError):
        policy(scopes=["Bad Scope"])
    with pytest.raises(ValidationError):
        policy(scopes=["conversation", "conversation"])


def test_policy_is_frozen_and_refuses_extra_fields():
    pol = policy()
    with pytest.raises(ValidationError):
        pol.rate_per_minute = 10
    with pytest.raises(ValidationError):
        IntegratorPolicy(domains=["afi.tn"], unknown=True)


def test_name_and_issuer_are_required(repo):
    with pytest.raises(contract.InvalidInput):
        contract.issue_api_key("   ", policy(), issued_by="admin", repo=repo)
    with pytest.raises(contract.InvalidInput):
        contract.issue_api_key("Integrator", policy(), issued_by="  ", repo=repo)
    assert repo.get_api_key("anything") is None


def test_issue_is_refused_when_the_audit_is_down(repo, monkeypatch):
    def down(event):
        raise RuntimeError("audit store down")

    monkeypatch.setattr("modules.identity.service.audit.record", down)
    with pytest.raises(contract.AuditUnavailable):
        issue(repo)
    assert repo._api_keys == {}
