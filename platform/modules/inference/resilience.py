"""Resilience: budgets, retry with backoff and fallback over an already-filtered chain of models.

Pure orchestration: this file never decides eligibility and never opens a socket. The caller gives the
chain of eligible models and one callable per attempt; the clock and the sleeper are injectable.
The attempts returned hold a model id, a provider, an outcome kind and a latency, never a payload.
"""
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

from kernel.config import InferenceSettings
from modules.inference.adapters.base import Budget, ProviderError
from modules.inference.contract import Priority

log = logging.getLogger("afi.inference.resilience")

M = TypeVar("M")
T = TypeVar("T")


@dataclass(frozen=True)
class ClassPolicy:
    """Time and retry limits of one priority class."""

    connect_s: float
    read_s: float
    attempt_s: float
    call_s: float
    max_attempts: int
    backoff_s: float


def policy_for(priority: Priority, settings: InferenceSettings) -> ClassPolicy:
    prefix = "live" if priority == "live" else "background"
    if priority not in ("live", "background"):  # fail closed on a value outside the contract
        raise ValueError("unknown priority class")
    return ClassPolicy(
        connect_s=getattr(settings, f"{prefix}_connect_s"),
        read_s=getattr(settings, f"{prefix}_read_s"),
        attempt_s=getattr(settings, f"{prefix}_attempt_s"),
        call_s=getattr(settings, f"{prefix}_call_s"),
        max_attempts=getattr(settings, f"{prefix}_max_attempts"),
        backoff_s=getattr(settings, f"{prefix}_backoff_s"),
    )


@dataclass(frozen=True)
class Attempt:
    """One attempt, as the meter needs it. No payload."""

    model_id: str
    provider: str
    attempt: int
    ok: bool
    error_kind: str | None
    latency_ms: int


@dataclass(frozen=True)
class ChainOutcome(Generic[M, T]):
    """`value` and `served_by` are None when every attempt failed or the budget ran out."""

    value: T | None
    served_by: M | None
    attempts: list[Attempt]


def run_chain(
    models: Sequence[M],
    call: Callable[[M, Budget], T],
    policy: ClassPolicy,
    *,
    started_at: float,
    model_id: Callable[[M], str],
    provider: Callable[[M], str],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> ChainOutcome[M, T]:
    """Try each model in order, retrying provider failures that are worth retrying.

    Whole-call deadline: started_at + call_s, backoff sleeps included. A failure that is not retryable
    (any kind outside RETRYABLE, so an unknown kind too) goes straight to the next model. A 429 whose
    `retry_after_s` is at least the time left goes to the next model without sleeping; otherwise the
    sleep is the longer of the exponential backoff and `retry_after_s`, capped by the time left. Any
    other exception is an `unexpected` failure and goes to the next model. When no time remains the
    chain stops and the outcome holds no value.
    """
    deadline = started_at + policy.call_s
    attempts: list[Attempt] = []
    for model in models:
        mid, prov = model_id(model), provider(model)
        for number in range(1, policy.max_attempts + 1):
            now = clock()
            remaining = deadline - now
            if remaining <= 0:
                return ChainOutcome(None, None, attempts)
            budget = Budget(
                connect_s=min(policy.connect_s, remaining),
                read_s=min(policy.read_s, remaining),
                deadline=now + min(policy.attempt_s, remaining),
            )
            retryable = False
            retry_after: float | None = None
            try:
                value = call(model, budget)
            except ProviderError as exc:
                kind = exc.kind
                retryable = exc.retryable
                retry_after = exc.retry_after_s
            except Exception as exc:  # noqa: BLE001 - any provider-side surprise falls back
                kind = "unexpected"
                log.warning("unexpected failure in attempt: %s", type(exc).__name__)
            else:
                latency = _ms(clock() - now)
                attempts.append(Attempt(mid, prov, number, True, None, latency))
                log.debug("model=%s attempt=%d ok=True kind=None latency_ms=%d", mid, number, latency)
                return ChainOutcome(value, model, attempts)
            latency = _ms(clock() - now)
            attempts.append(Attempt(mid, prov, number, False, kind, latency))
            log.debug("model=%s attempt=%d ok=False kind=%s latency_ms=%d", mid, number, kind, latency)
            if not retryable or number >= policy.max_attempts:
                break
            left = deadline - clock()
            if left <= 0:
                return ChainOutcome(None, None, attempts)
            if retry_after is not None and retry_after >= left:
                break  # more than the call has left: the next model, without sleeping
            sleep(min(max(policy.backoff_s * 2 ** (number - 1), retry_after or 0), left))
    return ChainOutcome(None, None, attempts)


def _ms(seconds: float) -> int:
    return max(0, round(seconds * 1000))
