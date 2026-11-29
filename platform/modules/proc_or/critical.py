"""The one critical-lot rule: threshold, predicate and order shared by the DG synthesis and the briefing.

Pure: no I/O, no logging. The rule is `risk is not None and (risk >= threshold or offers expired)`; the order is
highest risk first, then fewest days left (unknown last), then lot id read numerically ("2.9" before "2.10").
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from modules.proc_or.contract import LotRisk

CRITICAL_THRESHOLD: float = 0.5   # the briefing's threshold, also the default of `save_all`


def lot_sort_key(lot_id: str) -> tuple[int, int]:
    """Numeric lot id: ("2.9") sorts before ("2.10")."""
    head, _, tail = lot_id.partition(".")
    return (int(head) if head.isdigit() else 0, int(tail) if tail.isdigit() else 0)


def is_critical(risk: LotRisk, threshold: float = CRITICAL_THRESHOLD) -> bool:
    """A known risk at or above the threshold, or offers already expired (whatever the risk)."""
    return risk.risk is not None and (risk.risk >= threshold or "expired" in risk.flags)


def rank_critical(risks: Sequence[LotRisk], threshold: float = CRITICAL_THRESHOLD) -> list[LotRisk]:
    """Critical lots only, in display order: risk descending, days left ascending (unknown last), lot id numeric."""
    critical = [r for r in risks if is_critical(r, threshold)]
    return sorted(critical, key=lambda r: (
        -r.risk, r.days_left if r.days_left is not None else 10 ** 9, lot_sort_key(r.lot_id)))
