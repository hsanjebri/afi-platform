"""In-memory learning store: the same rules as the SQL one, for tests and local runs.

Decision ids come from a process-wide counter, so two stores in one process never reuse an audit dedupe key.
"""
import itertools
import threading
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime

from modules.dalila_learning.contract import (
    ClaimLost,
    Decision,
    Evidence,
    MappingScore,
    TermCounts,
)
from modules.dalila_learning.store import Candidate, RunRow

_decision_ids = itertools.count(1)


@dataclass
class _Synonym:
    term: str
    concept_iri: str
    state: str
    run_id: str | None
    token: int | None
    run_date: date | None
    conversations: int
    dates: int


class MemoryLearningStore:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.evidence: dict[tuple[str, str], Evidence] = {}
        self.synonyms: dict[str, _Synonym] = {}
        self.blocked: set[str] = set()
        self.runs: dict[date, RunRow] = {}
        self.claim_row: tuple[int, date] | None = None
        self.decisions: list[Decision] = []

    # evidence
    def add_evidence(self, evidence: Evidence) -> bool:
        with self.lock:
            key = (evidence.term_normalized, evidence.conversation_id)
            if key in self.evidence or evidence.term_normalized in self.blocked:
                return False
            self.evidence[key] = evidence
            return True

    def counts(self, terms: Sequence[str]) -> dict[str, TermCounts]:
        wanted = set(terms)
        with self.lock:
            rows = [e for e in self.evidence.values() if e.term_normalized in wanted]
        result: dict[str, TermCounts] = {}
        for term in wanted:
            mine = [e for e in rows if e.term_normalized == term]
            if not mine:
                continue
            per_concept: dict[str, int] = {}
            for e in mine:
                per_concept[e.concept_iri] = per_concept.get(e.concept_iri, 0) + 1
            result[term] = TermCounts(conversations=len({e.conversation_id for e in mine}),
                                      dates=len({e.typed_date for e in mine}), per_concept=per_concept)
        return result

    def evidence_terms(self) -> list[str]:
        with self.lock:
            return sorted({term for term, _ in self.evidence})

    def purge_evidence(self, before: date) -> int:
        with self.lock:
            old = [key for key, e in self.evidence.items() if e.typed_date < before]
            for key in old:
                del self.evidence[key]
        return len(old)

    # synonyms
    def lookup(self, term: str, staged_run: str | None) -> list[str]:
        with self.lock:
            row = self.synonyms.get(term)
            if row is None:
                return []
            if row.state == "published" or (row.state == "staged" and staged_run is not None
                                            and row.run_id == staged_run):
                return [row.concept_iri]
            return []

    def published(self) -> dict[str, str]:
        with self.lock:
            return {t: s.concept_iri for t, s in self.synonyms.items() if s.state == "published"}

    def known_terms(self) -> set[str]:
        with self.lock:
            return set(self.synonyms) | set(self.blocked)

    def _decision(self, kind: str, row: _Synonym, now: datetime, by: str, reason: str) -> Decision:
        decision = Decision(id=next(_decision_ids), kind=kind, term=row.term, concept_iri=row.concept_iri, at=now,
                            by=by, reason=reason, conversations=row.conversations, dates=row.dates, audited=False)
        self.decisions.append(decision)
        return decision

    def withdraw(self, term: str, by: str, now: datetime) -> Decision | None:
        with self.lock:
            row = self.synonyms.get(term)
            if row is None or row.state not in ("published", "staged"):
                return None
            row.state = "withdrawn"
            self.blocked.add(term)
            return self._decision("withdrawn", row, now, by, "undo")

    # outbox
    def unaudited(self) -> list[Decision]:
        with self.lock:
            return [d for d in self.decisions if not d.audited]

    def mark_audited(self, ids: Sequence[int]) -> None:
        wanted = set(ids)
        with self.lock:
            self.decisions = [d.model_copy(update={"audited": True}) if d.id in wanted else d
                              for d in self.decisions]

    # the night
    def _fence(self, token: int) -> None:
        if self.claim_row is None or self.claim_row[0] != token:
            raise ClaimLost()

    def claim(self, run_date: date) -> int:
        with self.lock:
            token = (self.claim_row[0] if self.claim_row else 0) + 1
            self.claim_row = (token, run_date)
            return token

    def get_run(self, run_date: date) -> RunRow | None:
        with self.lock:
            return self.runs.get(run_date)

    def save_run(self, run_date: date, token: int, baseline: MappingScore, now: datetime) -> str:
        with self.lock:
            self._fence(token)
            for term in [t for t, s in self.synonyms.items() if s.state == "staged"]:
                del self.synonyms[term]
            run_id = uuid.uuid4().hex
            self.runs[run_date] = RunRow(id=run_id, run_date=run_date, token=token, state="staged",
                                         baseline=baseline, staged=0, published=0, rejected=0)
            return run_id

    def _run(self, run_id: str) -> RunRow:
        return next(r for r in self.runs.values() if r.id == run_id)

    def _put(self, run: RunRow) -> None:
        self.runs[run.run_date] = run

    def adopt_run(self, run_id: str, token: int) -> None:
        with self.lock:
            self._fence(token)
            run = self._run(run_id)
            self._put(replace(run, token=token, state="staged"))
            for row in self.synonyms.values():
                if row.state == "staged" and row.run_id == run_id:
                    row.token = token

    def stage(self, run_id: str, token: int, run_date: date, rows: Sequence[Candidate], now: datetime) -> int:
        with self.lock:
            self._fence(token)
            added = 0
            for c in rows:
                if c.term in self.synonyms or c.term in self.blocked:
                    continue
                self.synonyms[c.term] = _Synonym(c.term, c.concept_iri, "staged", run_id, token, run_date,
                                                 c.conversations, c.dates)
                added += 1
            self._put(replace(self._run(run_id), staged=added))
            return added

    def count_published(self, run_date: date) -> int:
        with self.lock:
            return sum(1 for s in self.synonyms.values()
                       if s.run_date == run_date and s.state in ("published", "withdrawn"))

    def reject(self, run_id: str, token: int, reason: str, now: datetime) -> list[Decision]:
        with self.lock:
            self._fence(token)
            out = []
            for row in sorted(self.synonyms.values(), key=lambda s: s.term):
                if row.state == "staged" and row.run_id == run_id:
                    row.state = "rejected"
                    out.append(self._decision("rejected", row, now, "system", reason))
            return out

    def promote(self, run_id: str, token: int, run_date: date, max_publications: int,
                now: datetime) -> list[Decision]:
        with self.lock:
            self._fence(token)
            room = max(0, max_publications - self.count_published(run_date))
            mine = [s for s in self.synonyms.values() if s.state == "staged" and s.run_id == run_id]
            mine.sort(key=lambda s: (-s.conversations, s.term))
            out = []
            for row in mine:
                if row.term in self.blocked or room <= 0:
                    del self.synonyms[row.term]
                    continue
                row.state = "published"
                room -= 1
                out.append(self._decision("published", row, now, "system", "evidence"))
            return out

    def complete_run(self, run_id: str, token: int, published: int, rejected: int, now: datetime) -> None:
        with self.lock:
            self._fence(token)
            self._put(replace(self._run(run_id), state="completed", published=published, rejected=rejected))

    def defer_run(self, run_id: str, token: int, reason: str, now: datetime) -> None:
        with self.lock:
            self._fence(token)
            self._put(replace(self._run(run_id), state="deferred"))

    def ping(self) -> None:
        return None
