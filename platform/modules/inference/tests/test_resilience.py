import logging

import pytest

from kernel.config import InferenceSettings
from modules.inference.adapters.base import RETRYABLE, ProviderError
from modules.inference.resilience import ClassPolicy, policy_for, run_chain


class Clock:
    def __init__(self, t: float = 100.0):
        self.t = t
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s


POLICY = ClassPolicy(connect_s=3, read_s=20, attempt_s=25, call_s=60, max_attempts=3, backoff_s=1.0)


def run(models, script, policy=POLICY, clock=None, started_at=None, cost=0.0):
    """script: dict model -> list of results (exception instance raised, else returned)."""
    clock = clock or Clock()
    seen = []
    pos = {m: 0 for m in models}

    def call(model, budget):
        seen.append((model, budget))
        clock.t += cost
        r = script[model][min(pos[model], len(script[model]) - 1)]
        pos[model] += 1
        if isinstance(r, BaseException):
            raise r
        return r

    out = run_chain(models, call, policy, started_at=clock.t if started_at is None else started_at,
                    model_id=lambda m: m, provider=lambda m: "fake", clock=clock, sleep=clock.sleep)
    return out, seen, clock


def test_first_model_success_makes_one_attempt():
    out, seen, clock = run(["a", "b"], {"a": ["ok"], "b": ["no"]})
    assert out.value == "ok" and out.served_by == "a"
    assert len(out.attempts) == 1 and out.attempts[0].ok and out.attempts[0].error_kind is None
    assert len(seen) == 1 and clock.sleeps == []


def test_retryable_error_retries_then_succeeds():
    out, seen, clock = run(["a"], {"a": [ProviderError("timeout"), ProviderError("server", 503), "ok"]})
    assert out.value == "ok"
    assert [(x.attempt, x.ok, x.error_kind) for x in out.attempts] == [
        (1, False, "timeout"), (2, False, "server"), (3, True, None)]
    assert clock.sleeps == [1.0, 2.0]


@pytest.mark.parametrize("kind", ["auth", "client", "invalid_response", "not_configured", "not_local", "tls",
                                  "deadline", "unexpected", "something_new"])
def test_non_retryable_error_goes_straight_to_next_model(kind):
    out, seen, clock = run(["a", "b"], {"a": [ProviderError(kind)], "b": ["ok"]})
    assert out.served_by == "b" and out.value == "ok"
    assert [x.model_id for x in out.attempts] == ["a", "b"]
    assert out.attempts[0].error_kind == kind and clock.sleeps == []


@pytest.mark.parametrize("kind", sorted(RETRYABLE))
def test_retryable_kinds_are_retried(kind):
    out, _, _ = run(["a"], {"a": [ProviderError(kind), "ok"]})
    assert out.value == "ok" and len(out.attempts) == 2


def test_backoff_doubles_and_is_capped_by_remaining_time():
    pol = ClassPolicy(3, 20, 25, 10, 5, 4.0)
    out, _, clock = run(["a"], {"a": [ProviderError("server")]}, policy=pol, cost=1.0)
    # t=1 after attempt 1: sleep 4 (t=5); attempt 2 ends t=6: sleep min(8, 4)=4 (t=10): spent
    assert clock.sleeps == [4.0, 4.0]
    assert out.value is None and len(out.attempts) == 2


def test_backoff_doubles():
    pol = ClassPolicy(3, 20, 25, 1000, 4, 1.0)
    _, _, clock = run(["a"], {"a": [ProviderError("server")]}, policy=pol)
    assert clock.sleeps == [1.0, 2.0, 4.0]


def test_max_attempts_one_means_no_retry():
    pol = ClassPolicy(3, 20, 25, 60, 1, 1.0)
    out, seen, clock = run(["a", "b"], {"a": [ProviderError("timeout")], "b": ["ok"]}, policy=pol)
    assert out.served_by == "b" and len(seen) == 2 and clock.sleeps == []


def test_whole_call_deadline_stops_the_chain():
    pol = ClassPolicy(3, 20, 25, 10, 1, 1.0)
    out, seen, _ = run(["a", "b", "c"], {m: [ProviderError("timeout")] for m in "abc"}, policy=pol, cost=6.0)
    assert out.value is None and out.served_by is None
    assert [m for m, _ in seen] == ["a", "b"]  # c never called: 12s > 10s


def test_budget_exactly_spent_makes_no_attempt():
    clock = Clock(100.0)
    out, seen, _ = run(["a"], {"a": ["ok"]}, clock=clock, started_at=40.0)  # deadline 100.0 == now
    assert seen == [] and out.value is None and out.attempts == []


def test_deadline_counts_from_started_at():
    clock = Clock(100.0)
    pol = ClassPolicy(3, 20, 25, 10, 1, 1.0)
    out, seen, _ = run(["a"], {"a": ["ok"]}, policy=pol, clock=clock, started_at=95.0)  # 5s left of 10
    assert (seen[0][1].connect_s, seen[0][1].read_s, seen[0][1].deadline) == (3, 5.0, 105.0)
    assert out.value == "ok"


def test_attempt_budget_never_exceeds_remaining_call_time():
    clock = Clock(100.0)
    pol = ClassPolicy(3, 20, 25, 4, 1, 1.0)
    _, seen, _ = run(["a"], {"a": ["ok"]}, policy=pol, clock=clock, started_at=98.0)  # 2s left of 4
    b = seen[0][1]
    assert (b.connect_s, b.read_s, b.deadline) == (2.0, 2.0, 102.0)


def test_attempt_budget_uses_policy_when_time_is_plentiful():
    _, seen, _ = run(["a"], {"a": ["ok"]})
    b = seen[0][1]
    assert (b.connect_s, b.read_s, b.deadline) == (3, 20, 125.0)


def test_backoff_longer_than_time_left_never_overruns():
    pol = ClassPolicy(3, 20, 25, 5, 3, 100.0)
    out, _, clock = run(["a", "b"], {"a": [ProviderError("server")], "b": ["ok"]}, policy=pol, cost=1.0)
    assert clock.sleeps == [4.0] and clock.t == 105.0  # capped; whole call ends at the deadline
    assert out.value is None


def test_single_model_chain_all_failed():
    out, _, _ = run(["a"], {"a": [ProviderError("auth")]})
    assert out.value is None and len(out.attempts) == 1


def test_empty_chain():
    out, seen, _ = run([], {})
    assert out.value is None and out.served_by is None and out.attempts == [] and seen == []


def test_unexpected_exception_falls_back(caplog):
    caplog.set_level(logging.DEBUG, logger="afi.inference")
    out, _, clock = run(["a", "b"], {"a": [ValueError("secret prompt text")], "b": ["ok"]})
    assert out.served_by == "b" and out.attempts[0].error_kind == "unexpected" and clock.sleeps == []
    assert "secret prompt text" not in caplog.text
    assert any(r.levelno == logging.WARNING and "ValueError" in r.getMessage() for r in caplog.records)


def test_all_failed_returns_none_with_every_attempt():
    out, _, _ = run(["a", "b"], {"a": [ProviderError("timeout")], "b": [ProviderError("auth")]})
    assert out.value is None and out.served_by is None
    assert [(x.model_id, x.attempt, x.error_kind) for x in out.attempts] == [
        ("a", 1, "timeout"), ("a", 2, "timeout"), ("a", 3, "timeout"), ("b", 1, "auth")]


def test_latency_recorded_in_ms_and_attempt_holds_no_payload():
    out, _, _ = run(["a"], {"a": ["SECRET"]}, cost=0.25)
    att = out.attempts[0]
    assert att.latency_ms == 250
    assert "SECRET" not in repr(att)


def test_policy_for_reads_live_and_background_settings():
    s = InferenceSettings(live_call_s=61, live_attempt_s=30, background_call_s=700, background_backoff_s=3.0,
                          background_max_attempts=4)
    assert policy_for("live", s) == ClassPolicy(3, 20, 30, 61, 2, 0.25)
    assert policy_for("background", s) == ClassPolicy(5, 90, 120, 700, 4, 3.0, "background")


def test_policy_for_unknown_priority_fails_closed():
    with pytest.raises(ValueError):
        policy_for("urgent", InferenceSettings())  # type: ignore[arg-type]


# -- a 429's Retry-After (#197) ------------------------------------------------------------------


def test_retry_after_longer_than_time_left_moves_to_next_model():
    err = ProviderError("rate_limited", 429, retry_after_s=100.0)
    out, seen, clock = run(["a", "b"], {"a": [err], "b": ["ok"]})
    assert out.served_by == "b" and out.value == "ok"
    assert clock.sleeps == [] and [m for m, _ in seen] == ["a", "b"]
    assert out.attempts[0].error_kind == "rate_limited"


def test_retry_after_equal_to_time_left_moves_to_next_model():
    err = ProviderError("rate_limited", 429, retry_after_s=60.0)  # exactly call_s left
    out, _, clock = run(["a", "b"], {"a": [err], "b": ["ok"]})
    assert out.served_by == "b" and clock.sleeps == []


def test_retry_after_just_under_time_left_sleeps_retry_after():
    err = ProviderError("rate_limited", 429, retry_after_s=59.999)
    out, _, clock = run(["a"], {"a": [err, "ok"]})
    assert clock.sleeps == [59.999]
    assert out.served_by == "a" and out.value == "ok"


def test_retry_after_shorter_than_backoff_sleeps_backoff():
    err = ProviderError("rate_limited", 429, retry_after_s=0.25)
    out, _, clock = run(["a"], {"a": [err, "ok"]})
    assert clock.sleeps == [1.0]  # POLICY.backoff_s
    assert out.value == "ok"


def test_no_retry_after_keeps_exponential_backoff():
    out, _, clock = run(["a"], {"a": [ProviderError("rate_limited", 429), ProviderError("server", 503), "ok"]})
    assert clock.sleeps == [1.0, 2.0] and out.value == "ok"
