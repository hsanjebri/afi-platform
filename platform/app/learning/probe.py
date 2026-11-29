"""The evaluation probe of the learning loop: the Dalila evaluation set (#18) seen through `map_concepts`.

The night run publishes nothing unless this gate says the mapping of the evaluation questions does not regress
when the staged synonyms are visible. The questions come from the `fact_exact` and `no_answer` sets of Dalila;
only `eval/` is read, nothing is written.
"""
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from kernel.config import REPO_ROOT
from modules.dalila_learning.contract import PROBE_MIN_ITEMS, MappingScore, ProbeUnavailable
from modules.dalila_semantic.contract import InputRefused, map_concepts

log = logging.getLogger("app.learning.probe")

DALILA_TASKS = frozenset({"fact_exact", "no_answer"})


class DalilaMappingProbe:
    def __init__(self, questions: Sequence[str], *, map_fn: Callable[..., Any] = map_concepts) -> None:
        self.questions = tuple(questions)
        self._map = map_fn

    @classmethod
    def from_sets(cls, root: Path = REPO_ROOT / "eval") -> "DalilaMappingProbe":
        """The questions of the active Dalila sets; a set that cannot be read leaves the probe empty (it defers)."""
        from app.evaluation.loader import load_all
        try:
            corpus = load_all(root)
        except Exception as exc:   # the night defers on an unreadable set: only the class name is logged
            log.warning("evaluation sets unreadable: %s", type(exc).__name__)
            return cls(())
        questions = [item.question for found in corpus.sets
                     if found.product == "dalila" and found.task in DALILA_TASKS and found.status == "active"
                     for item in found.items]
        return cls(questions)

    def _iris(self, question: str, staged_run: str | None) -> tuple[str, ...]:
        try:
            mapping = self._map(question) if staged_run is None else self._map(question, staged_run=staged_run)
        except InputRefused:
            return ()
        except Exception as exc:
            raise ProbeUnavailable() from exc
        if mapping.status == "unavailable":
            raise ProbeUnavailable()
        return tuple(sorted(found.iri for found in mapping.matched))

    def baseline(self) -> MappingScore:
        if len(self.questions) < PROBE_MIN_ITEMS:
            raise ProbeUnavailable()
        snapshot = tuple(self._iris(question, None) for question in self.questions)
        if not any(snapshot):
            raise ProbeUnavailable()      # an empty reference would let any change pass: no empty gate
        return MappingScore(unchanged=len(snapshot), total=len(snapshot), snapshot=snapshot)

    def score(self, snapshot: tuple[tuple[str, ...], ...], *, staged_run: str) -> MappingScore:
        if len(snapshot) != len(self.questions):
            raise ProbeUnavailable()
        unchanged = sum(1 for question, before in zip(self.questions, snapshot, strict=True)
                        if self._iris(question, staged_run) == before)
        return MappingScore(unchanged=unchanged, total=len(snapshot))
