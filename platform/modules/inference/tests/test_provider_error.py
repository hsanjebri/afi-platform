"""The adapter port's error type: a quota kind outside the retryable set, and a retry delay that
never reaches the exception text."""
from modules.inference.adapters.base import RETRYABLE, ErrorKind, ProviderError


def test_quota_is_not_retryable():
    assert "quota" in ErrorKind.__args__
    assert "quota" not in RETRYABLE
    assert ProviderError("quota", 402).retryable is False


def test_retry_after_not_in_str():
    exc = ProviderError("rate_limited", 429, retry_after_s=12.5)
    assert exc.retry_after_s == 12.5
    assert str(exc) == "rate_limited status=429"
    assert "12.5" not in str(exc) and "12.5" not in repr(exc)
    assert exc.args == ("rate_limited", 429)
    assert ProviderError("timeout").retry_after_s is None


def test_unsupported_is_not_retryable():
    # a capability a provider will never have: retrying or falling back would only burn the budget
    assert "unsupported" in ErrorKind.__args__
    assert "unsupported" not in RETRYABLE
    error = ProviderError("unsupported")
    assert error.retryable is False
    assert "unsupported" in str(error)
