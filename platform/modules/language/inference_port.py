"""The only door from the language module to a model: bounded, time-boxed and never raising.

Every call runs on a module-level pool guarded by a semaphore taken without blocking. The caller waits at most
its budget; a call that outlives it is abandoned (its slot is freed when it finishes). Inference now also stops an
abandoned call shortly after the budget (budget plus DEADLINE_GRACE_S), which frees its slot. Every outcome is a status
string, never an exception. The caller's data level is passed unchanged (None stays None, which is
confidential). No text is logged.

Outcome mapping, in the order inference decides: the level gate, then the outbound scan, then the egress record,
then the provider. `PolicyBlocked` (the gate, or a scan finding) is "blocked", and a store failure never replaces
it. Any other inference failure (egress record not written, provider unavailable) is "unavailable". "timeout" is
only for this module's own budget running out before inference has answered (decided by timestamps: any outcome
that was not known within the budget of submission is "timeout", whatever it was); "busy" is for no free slot.
"""
import contextvars
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import TYPE_CHECKING

from modules.inference import contract as inference

if TYPE_CHECKING:
    from kernel.data_levels import DataLevel
    from modules.language.contract import ModelStatus  # noqa: F401  (documents the status values)

log = logging.getLogger(__name__)

MAX_MODEL_CALLS = 8
DETECT_BUDGET_S = 3.0  # intended timeout rate at most 5 % of detection consults; see README
REFINE_BUDGET_S = 10.0
REWRITE_BUDGET_S = 20.0
DEADLINE_GRACE_S = 0.5  # to_confirm: inference stops an abandoned call this long after the budget

_now = time.monotonic  # replaceable clock, so tests can place the finish time on either side of the budget

_POOL = ThreadPoolExecutor(max_workers=MAX_MODEL_CALLS, thread_name_prefix="language-model")
_SLOTS = threading.BoundedSemaphore(MAX_MODEL_CALLS)


def _guarded(task: str, build_and_call):
    """Runs inside the pool: returns (result, status, finished) and never raises."""
    try:
        result = build_and_call()
        return result, "used", _now()
    except inference.PolicyBlocked:
        log.warning("language model call blocked: task=%s", task)
        return None, "blocked", _now()
    except Exception as exc:  # every failure maps to a status; the message may carry text, so only the class is logged
        log.warning("language model call failed: task=%s error=%s", task, type(exc).__name__)
        return None, "unavailable", _now()


def _run(task: str, budget_s: float, build_and_call):
    slots = _SLOTS
    if not slots.acquire(blocking=False):
        return None, "busy"
    try:
        ctx = contextvars.copy_context()
        started = _now()
        future: Future = _POOL.submit(ctx.run, _guarded, task, build_and_call)
    except Exception as exc:
        slots.release()
        log.warning("language model call not started: task=%s error=%s", task, type(exc).__name__)
        return None, "unavailable"
    future.add_done_callback(lambda _f: slots.release())
    try:
        result, status, finished = future.result(timeout=max(0.0, started + budget_s - _now()))
        if finished - started >= budget_s:
            log.warning("language model call finished after its budget: task=%s", task)
            return None, "timeout"
        return result, status
    except FutureTimeout:
        future.cancel()
        log.warning("language model call timed out: task=%s", task)
        return None, "timeout"
    except Exception as exc:
        log.warning("language model call failed: task=%s error=%s", task, type(exc).__name__)
        return None, "unavailable"


def build_decide_request(task: str, instruction: str, text: str, options: list[str],
                         level: "DataLevel | None", deadline_s: float | None = None) -> "inference.DecideRequest":
    """The one place a `decide` request of this module is made: production and the benchmark both call it."""
    return inference.DecideRequest(
        task=task,
        messages=[inference.Message(role="system", content=instruction, level="public"),
                  inference.Message(role="user", content=text, level=level)],
        options=options,
        options_level="public",
        deadline_s=deadline_s,
    )


def call_decide(task: str, instruction: str, text: str, options: list[str],
                level: "DataLevel | None", budget_s: float):
    """Ask `decide` to pick one of the options. Returns (Decision | None, status)."""
    def build_and_call():
        return inference.decide(build_decide_request(task, instruction, text, options, level,
                                                     budget_s + DEADLINE_GRACE_S))

    return _run(task, budget_s, build_and_call)


def call_generate(task: str, instruction: str, text: str, level: "DataLevel | None", budget_s: float,
                  max_tokens: int = 2048):
    """Ask `generate` for text. Returns (text | None, status)."""
    def build_and_call():
        request = inference.GenerateRequest(
            task=task,
            messages=[inference.Message(role="system", content=instruction, level="public"),
                      inference.Message(role="user", content=text, level=level)],
            max_tokens=max_tokens,
            deadline_s=budget_s + DEADLINE_GRACE_S,
        )
        return inference.generate(request).text

    return _run(task, budget_s, build_and_call)
