"""The only door from the language module to a model: bounded, time-boxed and never raising.

Every call runs on a module-level pool guarded by a semaphore taken without blocking. The caller waits at most
its budget; a call that outlives it is abandoned (its slot is freed when it finishes). Every outcome is a status
string, never an exception. The caller's data level is passed unchanged (None stays None, which is
confidential). No text is logged.

Outcome mapping, in the order inference decides: the level gate, then the outbound scan, then the egress record,
then the provider. `PolicyBlocked` (the gate, or a scan finding) is "blocked", and a store failure never replaces
it. Any other inference failure (egress record not written, provider unavailable) is "unavailable". "timeout" is
only for this module's own budget running out before inference has answered; "busy" is for no free slot.
"""
import contextvars
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import TYPE_CHECKING

from modules.inference import contract as inference

if TYPE_CHECKING:
    from kernel.data_levels import DataLevel
    from modules.language.contract import ModelStatus  # noqa: F401  (documents the status values)

log = logging.getLogger(__name__)

MAX_MODEL_CALLS = 8
DETECT_BUDGET_S = 3.0
REFINE_BUDGET_S = 10.0
REWRITE_BUDGET_S = 20.0

_POOL = ThreadPoolExecutor(max_workers=MAX_MODEL_CALLS, thread_name_prefix="language-model")
_SLOTS = threading.BoundedSemaphore(MAX_MODEL_CALLS)


def _guarded(task: str, build_and_call):
    """Runs inside the pool: returns (result, status) and never raises."""
    try:
        return build_and_call(), "used"
    except inference.PolicyBlocked:
        log.warning("language model call blocked: task=%s", task)
        return None, "blocked"
    except Exception as exc:  # every failure maps to a status; the message may carry text, so only the class is logged
        log.warning("language model call failed: task=%s error=%s", task, type(exc).__name__)
        return None, "unavailable"


def _run(task: str, budget_s: float, build_and_call):
    slots = _SLOTS
    if not slots.acquire(blocking=False):
        return None, "busy"
    try:
        ctx = contextvars.copy_context()
        future: Future = _POOL.submit(ctx.run, _guarded, task, build_and_call)
    except Exception as exc:
        slots.release()
        log.warning("language model call not started: task=%s error=%s", task, type(exc).__name__)
        return None, "unavailable"
    future.add_done_callback(lambda _f: slots.release())
    try:
        return future.result(timeout=budget_s)
    except FutureTimeout:
        future.cancel()
        log.warning("language model call timed out: task=%s", task)
        return None, "timeout"
    except Exception as exc:
        log.warning("language model call failed: task=%s error=%s", task, type(exc).__name__)
        return None, "unavailable"


def call_decide(task: str, instruction: str, text: str, options: list[str],
                level: "DataLevel | None", budget_s: float):
    """Ask `decide` to pick one of the options. Returns (Decision | None, status)."""
    def build_and_call():
        request = inference.DecideRequest(
            task=task,
            messages=[inference.Message(role="system", content=instruction, level="public"),
                      inference.Message(role="user", content=text, level=level)],
            options=options,
            options_level="public",
        )
        return inference.decide(request)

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
        )
        return inference.generate(request).text

    return _run(task, budget_s, build_and_call)
