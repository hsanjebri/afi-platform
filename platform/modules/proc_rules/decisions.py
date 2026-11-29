"""Decisions on internal rules: an append-only log, and the pure fold that reads a rule's state from it.

A rule's state never comes from the catalogue's `status`: only from the last decision that took effect, and only
while the snapshot the person reviewed (kind and fingerprint) is still the current one. No model and no automatic
process writes here; the functions that write are in internal.py and require a named person in an allowed role.
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Annotated, Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from kernel.config import get_settings

Action = Literal["validate", "deactivate", "undo"]
InternalState = Literal["active", "inactive", "review_needed"]

# Pinned in code: relabelling these in the catalogue (say internal -> contractual) never makes them anything else.
INTERNAL_RULE_IDS = frozenset({"evaluation_target", "dg_authorization_if_late_evaluation"})

_memory = None
_memory_lock = threading.Lock()


class RuleDecision(BaseModel):
    """One decision, as committed. `decision_id` and `effective_at` are set by the store at commit time."""
    model_config = ConfigDict(frozen=True)

    decision_id: int | None = None
    rule_id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,64}$")]
    action: Action
    kind_pinned: Annotated[str, StringConstraints(pattern=r"^(legal|contractual|internal|recommendation)$")]
    fingerprint: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    decided_by: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    role: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    note_ref: Annotated[str, StringConstraints(max_length=64)] | None = None
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    undoes: int | None = None
    effective_at: AwareDatetime | None = None


class DecisionStore(Protocol):
    def append(self, decision: RuleDecision) -> RuleDecision:
        """Append one row and return it with `decision_id` and `effective_at` set at commit time, in commit order
        per rule. There is no update and no delete."""
        ...

    def list(self, rule_id: str | None = None) -> list[RuleDecision]:
        """Every row (of one rule when given), by decision_id."""
        ...


def store() -> DecisionStore:
    global _memory
    if get_settings().rules_store == "memory":
        with _memory_lock:
            if _memory is None:
                from modules.proc_rules.decisions_memory import MemoryDecisionStore
                _memory = MemoryDecisionStore()
            return _memory
    from modules.proc_rules.decisions_sql import SqlDecisionStore
    return SqlDecisionStore()


def _reset_memory_store() -> None:
    global _memory
    with _memory_lock:
        _memory = None


def is_gated(rule_id: str, entry: dict) -> bool:
    """An internal rule: pinned in code, labelled internal, or ever decided on (the pin lives in the log)."""
    if rule_id in INTERNAL_RULE_IDS or entry.get("kind") == "internal":
        return True
    try:
        return bool(store().list(rule_id))
    except Exception:  # noqa: BLE001 - an unreadable log fails closed: the rule is treated as gated, so inactive
        return True


# ---- the pure fold ------------------------------------------------------------------
def visible(rows: list[RuleDecision], at: datetime | None) -> list[RuleDecision]:
    """The rows committed at or before `at` (all of them when None), in commit order."""
    ordered = sorted(rows, key=lambda r: r.decision_id or 0)
    if at is None:
        return ordered
    return [r for r in ordered if r.effective_at is not None and r.effective_at <= at]


def undone_ids(rows: list[RuleDecision]) -> set[int]:
    return {r.undoes for r in rows if r.action == "undo" and r.undoes is not None}


def last_effective(rows: list[RuleDecision], at: datetime | None = None) -> RuleDecision | None:
    """The last validate or deactivate that took effect: not itself undone, committed by `at`.

    An undo row is never the answer, and it removes only the row it names, so undoing the latest decision restores
    the one before it, not a neighbouring undo or a refused attempt (refused attempts are never stored)."""
    seen = visible(rows, at)
    gone = undone_ids(seen)
    live = [r for r in seen if r.action != "undo" and r.decision_id not in gone]
    return live[-1] if live else None


def fold(rows: list[RuleDecision], kind: str, fingerprint: str | None, at: datetime | None = None
         ) -> tuple[InternalState, RuleDecision | None, list[str]]:
    """(state, deciding row, flags) of one internal rule against its current kind and snapshot fingerprint.

    Active only when the last effective decision is a validate whose pinned kind and fingerprint both still match.
    A validate that no longer matches reads `review_needed` (inactive, fail closed): a newer note, an amendment,
    a catalogue edit or a relabel never switches a rule on. `fingerprint` None (unreadable snapshot) fails closed."""
    last = last_effective(rows, at)
    if last is None or last.action == "deactivate":
        return "inactive", last, []
    flags: list[str] = []
    if last.kind_pinned != kind:
        flags.append("kind_changed")
    if fingerprint is None:
        flags.append("snapshot_unreadable")
    elif last.fingerprint != fingerprint:
        flags.append("snapshot_changed")
    if flags:
        return "review_needed", last, ["review_needed", *flags]
    return "active", last, []
