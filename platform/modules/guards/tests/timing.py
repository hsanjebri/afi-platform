"""Load-independent time bounds for the worst-case input tests.

A fixed two-second limit fails when the machine is saturated, because even the processor time of the
calling thread inflates. So each case is compared with a small fixed reference workload timed with the same
clock just before it: the case must take less than `MULTIPLE` times the reference, and still less than the
module's hard limit. A regression that made a case several times slower than today still fails.
"""
import time
from contextlib import contextmanager

from modules.guards.text import normalise

HARD_LIMIT_S = 5
MULTIPLE = 60  # about twice the largest ratio seen on this machine (23 to 40); 7x slower than today fails
REFERENCE_TEXT = "abcdefgh " * 22_222 + "ab"  # 200,000 plain ASCII characters
RATIOS: list[tuple[str, float]] = []  # (label, case / reference), kept for diagnosis only


def reference_cpu() -> float:
    """Processor time of the calling thread for `normalise` on the fixed text: the larger of two runs."""
    assert len(REFERENCE_TEXT) == 200_000
    best = 0.0
    for _ in range(2):
        began = time.thread_time()
        normalise(REFERENCE_TEXT)
        best = max(best, time.thread_time() - began)
    return max(best, 1e-4)


@contextmanager
def bounded(label, hard_limit_s: float = HARD_LIMIT_S):
    """Time the body (thread time); fail if it takes `MULTIPLE` times the reference or the hard limit."""
    reference = reference_cpu()
    began = time.thread_time()
    yield
    cpu = time.thread_time() - began
    RATIOS.append((str(label), cpu / reference))
    assert cpu < hard_limit_s, (label, cpu)
    assert cpu < MULTIPLE * reference, (label, cpu, reference, cpu / reference)
