"""Rate limiting: N allowed, N+1 refused with a code-computed Retry-After, windows, per-client buckets, fail closed."""
import pytest

from kernel.ratelimit import MemoryLimiter, RateLimitUnavailable
from modules.dalila_api import service
from modules.dalila_api.contract import AccessRefusal
from modules.dalila_api.tests.api_helpers import HOST, api_client, api_key, install_identity

START = 1_800_000_000 - (1_800_000_000 % 60)


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def _reset():
    service._reset_for_tests()
    yield
    service._reset_for_tests()


def call(monkeypatch, client, origin=f"https://{HOST}"):
    return service.authorize(api_key(client), origin)


def test_n_requests_pass_and_n_plus_one_is_refused(monkeypatch):
    client = api_client(rate_per_minute=2)
    install_identity(monkeypatch, client)
    limiter = MemoryLimiter(Clock(START + 10))
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    assert call(monkeypatch, client).id == client.id
    assert call(monkeypatch, client).id == client.id
    with pytest.raises(AccessRefusal) as caught:
        call(monkeypatch, client)
    assert caught.value.code == "rate_limited"
    assert caught.value.retry_after == 50


def test_the_next_window_opens(monkeypatch):
    client = api_client(rate_per_minute=1)
    install_identity(monkeypatch, client)
    clock = Clock(START + 59)
    limiter = MemoryLimiter(clock)
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    assert call(monkeypatch, client).id == client.id
    with pytest.raises(AccessRefusal):
        call(monkeypatch, client)
    clock.now = START + 60
    assert call(monkeypatch, client).id == client.id


def test_two_integrators_have_independent_buckets(monkeypatch):
    alpha, beta = api_client("a" * 12, rate_per_minute=1), api_client("b" * 12, rate_per_minute=1)
    install_identity(monkeypatch, alpha, beta)
    limiter = MemoryLimiter(Clock(START))
    monkeypatch.setattr(service, "limiter", lambda: limiter)
    assert call(monkeypatch, alpha).id == alpha.id
    with pytest.raises(AccessRefusal):
        call(monkeypatch, alpha)
    assert call(monkeypatch, beta).id == beta.id  # alpha's refusal did not spend beta's quota


def test_a_broken_limiter_refuses(monkeypatch):
    client = api_client()
    install_identity(monkeypatch, client)

    class Broken:
        def hit(self, bucket, limit):
            raise RateLimitUnavailable("down")

    monkeypatch.setattr(service, "limiter", lambda: Broken())
    with pytest.raises(AccessRefusal) as caught:
        call(monkeypatch, client)
    assert caught.value.code == "limiter_unavailable"
    assert caught.value.retry_after is None


def test_any_limiter_failure_refuses(monkeypatch):
    client = api_client()
    install_identity(monkeypatch, client)

    class Exploding:
        def hit(self, bucket, limit):
            raise RuntimeError("connection string with a password")

    monkeypatch.setattr(service, "limiter", lambda: Exploding())
    with pytest.raises(AccessRefusal) as caught:
        call(monkeypatch, client)
    assert caught.value.code == "limiter_unavailable"
    assert "password" not in str(caught.value)
