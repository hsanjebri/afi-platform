"""Load-tolerant timing bound for the linear-time tests.

Processor time of the calling thread inflates when the machine is saturated, so a fixed figure
is fragile. Each case is compared with a fixed reference workload of this module, timed with the
same clock right before the case, and must stay under a multiple of it, plus a generous hard limit.
"""
import time
from contextlib import contextmanager

from modules.language.tokens import fact_tokens as _reference_scan

# 12x, not 6x: on current GitHub runners the "1 " * 100000 case costs ~6.5x the reference every run (not load),
# so 6x failed in CI on 2026-11-28. A quadratic regression on these 100k-char inputs would be hundreds of times
# the reference, so 12x still catches it; the hard limit below is unchanged.
MULTIPLE = 12.0
RECORDS: list[tuple[str, float, float]] = []

_REFERENCE_TEXT = "Bonjour, le dossier numero 12 est pret pour le depot. " * 3600


def _reference_cost() -> float:
    best = 0.0
    for _ in range(2):
        start = time.thread_time()
        _reference_scan(_REFERENCE_TEXT, frozenset())
        best = max(best, time.thread_time() - start)
    return best


@contextmanager
def bounded(label: str, hard_limit_s: float = 6.0):
    reference = _reference_cost()
    start = time.thread_time()
    yield
    cpu = time.thread_time() - start
    RECORDS.append((label, cpu, reference))
    assert cpu < hard_limit_s, f"{label}: {cpu:.2f}s of thread time, hard limit {hard_limit_s}s"
    assert cpu < MULTIPLE * reference, (
        f"{label}: {cpu:.2f}s of thread time is over {MULTIPLE}x the reference {reference:.3f}s"
    )
