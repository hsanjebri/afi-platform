"""The learning store: one port, a memory adapter for tests and a PostgreSQL adapter for the real thing.

`store()` follows `DALILA_LEARNING_STORE`; `reset()` is for tests only. Every write of a night run is conditional
on its claim token still being the current one (`ClaimLost` otherwise): a worker whose claim was taken over
writes nothing.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from modules.dalila_learning.contract import (
    Decision,
    Evidence,
    MappingScore,
    TermCounts,
)
from modules.dalila_learning.settings import get_learning_settings


@dataclass(frozen=True)
class Candidate:
    term: str
    concept_iri: str
    conversations: int
    dates: int


@dataclass(frozen=True)
class RunRow:
    id: str
    run_date: date
    token: int
    state: str                  # staged / completed / deferred
    baseline: MappingScore
    staged: int
    published: int
    rejected: int


class LearningStore(Protocol):
    # evidence
    def add_evidence(self, evidence: Evidence) -> bool:
        """False when this (term, conversation) pair is already there, or the term is blocked."""
        ...

    def counts(self, terms: Sequence[str]) -> dict[str, TermCounts]: ...

    def evidence_terms(self) -> list[str]: ...

    def purge_evidence(self, before: date) -> int:
        """Delete the evidence typed before this date; the number of rows deleted."""
        ...

    # synonyms
    def lookup(self, term: str, staged_run: str | None) -> list[str]: ...

    def published(self) -> dict[str, str]:
        """term -> concept IRI of every published synonym."""
        ...

    def known_terms(self) -> set[str]:
        """Every term with a synonym row in any state, or blocked: never proposed again."""
        ...

    def withdraw(self, term: str, by: str, now: datetime) -> Decision | None:
        """Published or staged -> withdrawn, term blocked, decision written; None when the term is unknown."""
        ...

    # audit outbox
    def unaudited(self) -> list[Decision]: ...

    def mark_audited(self, ids: Sequence[int]) -> None: ...

    # the night
    def claim(self, run_date: date) -> int:
        """Take the one global claim; its fencing token grows on every takeover."""
        ...

    def get_run(self, run_date: date) -> RunRow | None: ...

    def save_run(self, run_date: date, token: int, baseline: MappingScore, now: datetime) -> str:
        """Create the run (and drop the staged rows other runs left behind); the run id."""
        ...

    def adopt_run(self, run_id: str, token: int) -> None:
        """A resumed run and its staged rows now carry the new token."""
        ...

    def stage(self, run_id: str, token: int, run_date: date, rows: Sequence[Candidate], now: datetime) -> int: ...

    def count_published(self, run_date: date) -> int:
        """Synonyms published for this Tunis date, withdrawn ones included: the nightly cap is cumulative."""
        ...

    def reject(self, run_id: str, token: int, reason: str, now: datetime) -> list[Decision]: ...

    def promote(self, run_id: str, token: int, run_date: date, max_publications: int,
                now: datetime) -> list[Decision]:
        """Publish at most the room left for the date, in `(conversations desc, term asc)` order; drop the rest."""
        ...

    def complete_run(self, run_id: str, token: int, published: int, rejected: int, now: datetime) -> None: ...

    def defer_run(self, run_id: str, token: int, reason: str, now: datetime) -> None: ...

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
