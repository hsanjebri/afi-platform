"""The learning store: one port, a memory adapter for tests and a PostgreSQL adapter for the real thing.

`store()` follows `DALILA_LEARNING_STORE`; `reset()` is for tests only.
"""
from collections.abc import Sequence
from datetime import date
from typing import Protocol

from modules.dalila_learning.contract import Evidence, TermCounts
from modules.dalila_learning.settings import get_learning_settings


class LearningStore(Protocol):
    def add_evidence(self, evidence: Evidence) -> bool:
        """False when this (term, conversation) pair is already there: a conversation counts once per term."""
        ...

    def counts(self, terms: Sequence[str]) -> dict[str, TermCounts]: ...

    def purge_evidence(self, before: date) -> int:
        """Delete the evidence typed before this date; the number of rows deleted."""
        ...

    def ping(self) -> None:
        """Raise when the store cannot be read."""
        ...


_memory = None


def store() -> LearningStore:
    global _memory
    if get_learning_settings().store == "memory":
        if _memory is None:
            from modules.dalila_learning.adapters.memory import MemoryLearningStore
            _memory = MemoryLearningStore()
        return _memory
    from modules.dalila_learning.adapters.sql import SqlLearningStore
    return SqlLearningStore()


def reset() -> None:
    """Tests only: the next use starts from an empty memory store."""
    global _memory
    _memory = None
