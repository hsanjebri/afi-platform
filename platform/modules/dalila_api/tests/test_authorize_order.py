"""The fixed authorization order: key, then domain, then scope, then rate."""
import pytest

from kernel.ratelimit import MemoryLimiter
from modules.dalila_api import service
from modules.dalila_api.contract import AccessRefusal
from modules.dalila_api.tests.api_helpers import api_client, api_key, install_identity


class Clock:
    def __init__(self, now: float = 1_800_000_000) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def _reset():
    service._reset_for_tests()
    yield
    service._reset_for_tests()


def refusal(*args, **kwargs) -> str:
    with pytest.raises(AccessRefusal) as caught:
        service.authorize(*args, **kwargs)
    return caught.value.code


def test_no_key_comes_first(monkeypatch):
    client = api_client()
    install_identity(monkeypatch, client)
    assert refusal(None, "https://integrator.example") == "no_key"
    assert refusal("", "https://integrator.example") == "no_key"
    assert refusal("   ", None) == "no_key"


def test_an_unknown_key_is_bad_key(monkeypatch):
    install_identity(monkeypatch, api_client())
    assert refusal("dik_" + "b" * 12 + "_" + "s" * 43, None) == "bad_key"


def test_a_wrong_domain_is_refused_before_the_scope(monkeypatch):
    client = api_client(domains=("afi.tn",), scopes=("mcp",))
    install_identity(monkeypatch, client)
    assert refusal(api_key(client), "https://evil.example", scope="conversation") == "wrong_domain"


def test_a_missing_scope_is_refused(monkeypatch):
    client = api_client(scopes=("mcp",))
    install_identity(monkeypatch, client)
    assert refusal(api_key(client), None, scope="conversation") == "scope"


def test_absent_origin_is_missing_origin_when_not_allowed(monkeypatch):
    client = api_client(allow_no_origin=False)
    install_identity(monkeypatch, client)
    assert refusal(api_key(client), None) == "missing_origin"


def test_a_valid_key_with_its_domain_and_scope_passes(monkeypatch):
    client = api_client(scopes=("conversation", "mcp"))
    install_identity(monkeypatch, client)
    monkeypatch.setattr(service, "limiter", lambda: MemoryLimiter(Clock()))
    assert service.authorize(api_key(client), "https://integrator.example").id == client.id
    assert service.authorize(api_key(client), None, scope="mcp").id == client.id


def test_a_domain_refusal_spends_no_quota(monkeypatch):
    client = api_client(rate_per_minute=1)
    install_identity(monkeypatch, client)
    limiter = MemoryLimiter(Clock())
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    for _ in range(3):
        assert refusal(api_key(client), "https://evil.example") == "wrong_domain"
    assert service.authorize(api_key(client), "https://integrator.example").id == client.id
    assert refusal(api_key(client), "https://integrator.example") == "rate_limited"
