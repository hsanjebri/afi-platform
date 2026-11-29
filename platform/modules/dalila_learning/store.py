"""dalila_learning store: evidence, synonym records, the decisions outbox, runs and the one night lock.

`LearningStore` is the port; `MemoryLearningStore` is the memory adapter (tests, `DALILA_LEARNING_STORE=memory`).
Every write of a night run takes a `Claim` and first checks that the lock row still carries the claim's token,
else it raises `Fenced` and writes nothing. In memory the store mutex plays the lock row.
"""
import threading
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from modules.dalila_learning.contract import ConceptRef, Fenced, NotPublished, Synonym, SynonymNotFound
from modules.dalila_learning.settings import get_dalila_learning_settings

EVALUATION_REGRESSED = "evaluation_regressed"


@dataclass(frozen=True)
class Claim:
    run_id: int
    token: int


@dataclass(frozen=True)
class ConceptEvidence:
    conversations: int
    dates: int


@dataclass(frozen=True)
class TermEvidence:
    term: str
    total_conversations: int          # distinct conversations for the term across all concepts
    by_concept: dict[ConceptRef, ConceptEvidence]


@dataclass(frozen=True)
class Decision:
    """An audit event waiting in the outbox; `id` is assigned by the store, `target` is the term."""
    action: str
    at: datetime
    actor: str
    actor_kind: str
    dedupe_key: str
    target: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    id: int | None = None
    audited: bool = False


@dataclass(frozen=True)
class NewRecord:
    """A record to insert: a staged candidate or a rejection (`reason` set)."""
    term: str
    concept: ConceptRef
    conversations: int
    dates: int
    consistency: str                  # "num/den"
    reason: str | None = None


class LearningStore(Protocol):
    # unfenced
    def add_evidence(self, term: str, concept: ConceptRef, conversation_ref: str, observed_at: datetime,
                     observed_on: date) -> bool: ...
    def purge_evidence(self, before: datetime) -> int: ...
    def term_evidence(self) -> list[TermEvidence]: ...
    def blocked_terms(self) -> set[str]: ...
    def live(self) -> dict[str, Synonym]: ...
    def published(self) -> dict[str, Synonym]: ...
    def published_on(self, day: date) -> int: ...
    def record_for(self, term: str, concept: ConceptRef) -> Synonym | None: ...
    def get(self, synonym_id: int) -> Synonym | None: ...
    def list_records(self, status: str | None, limit: int) -> list[Synonym]: ...
    def withdraw(self, synonym_id: int, by: str, at: datetime, decision: Decision) -> Synonym: ...
    def unaudited_decisions(self) -> list[Decision]: ...
    def mark_audited(self, decision_id: int) -> None: ...
    def completed_report(self, run_date: date) -> dict | None: ...
    # claim and fenced
    def claim(self, run_date: date, now: datetime, stale_after: timedelta) -> Claim | None: ...
    def adopt_staged(self, claim: Claim) -> str | None: ...
    def stage(self, claim: Claim, records: list[NewRecord], rejections: list[NewRecord],
              decisions: list[Decision], baseline: str) -> int: ...
    def staged_view(self, claim: Claim) -> dict[str, ConceptRef]: ...
    def settle(self, claim: Claim, publish: bool, room: int, decisions: list[Decision]) -> tuple[int, int]: ...
    def add_decision(self, claim: Claim, decision: Decision) -> Decision: ...
    def finish(self, claim: Claim, status: str, report_json: str, at: datetime) -> None: ...
    def release(self, claim: Claim) -> None: ...


@dataclass
class _Record:
    id: int
    term: str
    concept: ConceptRef
    status: str
    reason: str | None
    conversations: int
    dates: int
    consistency: str
    run_date: date
    decided_at: datetime | None
    run_id: int | None = None
    token: int | None = None
    published_on: date | None = None
    withdrawn_at: datetime | None = None
    withdrawn_by: str | None = None

    def view(self) -> Synonym:
        return Synonym(id=self.id, term=self.term, concept=self.concept, status=self.status,  # type: ignore[arg-type]
                       reason=self.reason, conversations=self.conversations, dates=self.dates,
                       consistency=self.consistency, run_date=self.run_date, published_on=self.published_on,
                       decided_at=self.decided_at, withdrawn_at=self.withdrawn_at, withdrawn_by=self.withdrawn_by)


@dataclass
class _Run:
    run_id: int
    run_date: date
    token: int
    started_at: datetime
    status: str = "running"
    baseline: str | None = None
    report: str = "{}"


class MemoryLearningStore:
    def __init__(self) -> None:
        self._mutex = threading.RLock()                   # also the lock row of the night run
        self._evidence: dict[tuple[str, str], tuple[ConceptRef, datetime, date]] = {}
        self._records: dict[int, _Record] = {}
        self._decisions: dict[int, Decision] = {}
        self._runs: dict[int, _Run] = {}
        self._lock_run_id: int | None = None
        self._lock_token = 0
        self._lock_claimed_at: datetime | None = None
        self._next_record = 1
        self._next_decision = 1
        self._next_run = 1

    # -- helpers (callers hold the mutex)
    def _check(self, claim: Claim) -> None:
        if self._lock_token != claim.token or self._lock_run_id != claim.run_id:
            raise Fenced(f"claim {claim.run_id}/{claim.token} is no longer current")

    def _add_decision(self, decision: Decision) -> Decision:
        for existing in self._decisions.values():
            if existing.dedupe_key == decision.dedupe_key:
                return existing
        stored = replace(decision, id=self._next_decision, audited=False)
        self._next_decision += 1
        self._decisions[stored.id] = stored  # type: ignore[index]
        return stored

    def _blocked(self) -> set[str]:
        return {r.term for r in self._records.values() if r.status == "withdrawn"}

    def _live_terms(self) -> set[str]:
        return {r.term for r in self._records.values() if r.status in ("staged", "published")}

    def _insert(self, run: _Run, new: NewRecord, status: str, at: datetime | None) -> _Record:
        record = _Record(id=self._next_record, term=new.term, concept=new.concept, status=status, reason=new.reason,
                         conversations=new.conversations, dates=new.dates, consistency=new.consistency,
                         run_date=run.run_date, decided_at=at)
        self._next_record += 1
        self._records[record.id] = record
        return record

    # -- unfenced
    def add_evidence(self, term, concept, conversation_ref, observed_at, observed_on) -> bool:
        with self._mutex:
            if term in self._blocked() or (term, conversation_ref) in self._evidence:
                return False
            self._evidence[(term, conversation_ref)] = (concept, observed_at, observed_on)
            return True

    def purge_evidence(self, before: datetime) -> int:
        with self._mutex:
            old = [key for key, (_, at, _) in self._evidence.items() if at < before]
            for key in old:
                del self._evidence[key]
            return len(old)

    def term_evidence(self) -> list[TermEvidence]:
        with self._mutex:
            grouped: dict[str, dict[ConceptRef, list[date]]] = {}
            for (term, _), (concept, _, day) in self._evidence.items():
                grouped.setdefault(term, {}).setdefault(concept, []).append(day)
            return [TermEvidence(term=term, total_conversations=sum(len(days) for days in by.values()),
                                 by_concept={c: ConceptEvidence(len(days), len(set(days))) for c, days in by.items()})
                    for term, by in sorted(grouped.items())]

    def blocked_terms(self) -> set[str]:
        with self._mutex:
            return self._blocked()

    def live(self) -> dict[str, Synonym]:
        with self._mutex:
            return {r.term: r.view() for r in self._records.values() if r.status in ("staged", "published")}

    def published(self) -> dict[str, Synonym]:
        with self._mutex:
            return {r.term: r.view() for r in self._records.values() if r.status == "published"}

    def published_on(self, day: date) -> int:
        with self._mutex:
            return sum(1 for r in self._records.values() if r.status == "published" and r.published_on == day)

    def record_for(self, term: str, concept: ConceptRef) -> Synonym | None:
        with self._mutex:
            found = [r for r in self._records.values() if r.term == term and r.concept == concept]
            return max(found, key=lambda r: r.id).view() if found else None

    def get(self, synonym_id: int) -> Synonym | None:
        with self._mutex:
            record = self._records.get(synonym_id)
            return record.view() if record else None

    def list_records(self, status: str | None, limit: int) -> list[Synonym]:
        with self._mutex:
            found = [r for r in self._records.values() if status is None or r.status == status]
            return [r.view() for r in sorted(found, key=lambda r: -r.id)[:limit]]

    def withdraw(self, synonym_id: int, by: str, at: datetime, decision: Decision) -> Synonym:
        with self._mutex:
            record = self._records.get(synonym_id)
            if record is None:
                raise SynonymNotFound(str(synonym_id))
            if record.status != "published":
                raise NotPublished(str(synonym_id))
            record.status, record.withdrawn_at, record.withdrawn_by = "withdrawn", at, by
            self._add_decision(decision)
            return record.view()

    def unaudited_decisions(self) -> list[Decision]:
        with self._mutex:
            return [d for _, d in sorted(self._decisions.items()) if not d.audited]

    def mark_audited(self, decision_id: int) -> None:
        with self._mutex:
            if decision_id in self._decisions:
                self._decisions[decision_id] = replace(self._decisions[decision_id], audited=True)

    def completed_report(self, run_date: date) -> dict | None:
        import json
        with self._mutex:
            for run in self._runs.values():
                if run.run_date == run_date and run.status == "completed":
                    return json.loads(run.report)
            return None

    # -- claim and fenced
    def claim(self, run_date: date, now: datetime, stale_after: timedelta) -> Claim | None:
        with self._mutex:
            if (self._lock_run_id is not None and self._lock_claimed_at is not None
                    and now - self._lock_claimed_at <= stale_after):
                return None
            run = _Run(run_id=self._next_run, run_date=run_date, token=self._lock_token + 1, started_at=now)
            self._next_run += 1
            self._runs[run.run_id] = run
            self._lock_run_id, self._lock_token, self._lock_claimed_at = run.run_id, run.token, now
            return Claim(run.run_id, run.token)

    def adopt_staged(self, claim: Claim) -> str | None:
        with self._mutex:
            self._check(claim)
            baseline = None
            for record in self._records.values():
                if record.status == "staged" and record.run_id != claim.run_id:
                    previous = self._runs.get(record.run_id) if record.run_id is not None else None
                    if previous is not None and previous.baseline is not None:
                        baseline = previous.baseline
                    record.run_id, record.token = claim.run_id, claim.token
            if baseline is not None:
                self._runs[claim.run_id].baseline = baseline
            return baseline

    def stage(self, claim, records, rejections, decisions, baseline) -> int:
        with self._mutex:
            self._check(claim)
            run = self._runs[claim.run_id]
            at_by_term = {d.target: d.at for d in decisions}
            blocked, live = self._blocked(), self._live_terms()
            staged = 0
            for new in records:
                if new.term in blocked or new.term in live:
                    continue
                record = self._insert(run, new, "staged", at_by_term.get(new.term))
                record.run_id, record.token = claim.run_id, claim.token
                live.add(new.term)
                staged += 1
            for new in rejections:
                existing = self.record_for(new.term, new.concept)
                if existing is not None and existing.status == "rejected":
                    continue
                self._insert(run, new, "rejected", at_by_term.get(new.term))
            for decision in decisions:
                self._add_decision(decision)
            run.baseline = baseline
            return staged

    def staged_view(self, claim: Claim) -> dict[str, ConceptRef]:
        with self._mutex:
            self._check(claim)
            return {r.term: r.concept for r in self._records.values()
                    if r.status == "staged" and r.run_id == claim.run_id and r.token == claim.token}

    def settle(self, claim: Claim, publish: bool, room: int, decisions: list[Decision]) -> tuple[int, int]:
        """Settles this run's staged rows. Returns (settled, dropped): settled is promoted (publish) or rejected
        (not publish); dropped are staged rows trimmed by `room`, deleted with no decision. Only the decisions whose
        target is a settled term are stored."""
        with self._mutex:
            self._check(claim)
            run = self._runs[claim.run_id]
            mine = sorted((r for r in self._records.values()
                           if r.status == "staged" and r.run_id == claim.run_id and r.token == claim.token),
                          key=lambda r: (-r.conversations, r.term))
            by_term = {d.target: d for d in decisions}
            settled: list[_Record] = []
            dropped = 0
            if publish:
                keep = mine[:max(room, 0)]
                for record in mine[len(keep):]:
                    del self._records[record.id]
                    dropped += 1
                for record in keep:
                    record.status, record.published_on = "published", run.run_date
                    record.run_id = record.token = None
                    settled.append(record)
            else:
                for record in mine:
                    record.status, record.reason = "rejected", EVALUATION_REGRESSED
                    record.run_id = record.token = None
                    settled.append(record)
            for record in settled:
                decision = by_term.get(record.term)
                if decision is not None:
                    record.decided_at = decision.at
                    self._add_decision(decision)
            return len(settled), dropped

    def add_decision(self, claim: Claim, decision: Decision) -> Decision:
        with self._mutex:
            self._check(claim)
            return self._add_decision(decision)

    def finish(self, claim: Claim, status: str, report_json: str, at: datetime) -> None:
        with self._mutex:
            self._check(claim)
            run = self._runs[claim.run_id]
            run.status, run.report = status, report_json

    def release(self, claim: Claim) -> None:
        with self._mutex:
            self._check(claim)
            self._lock_run_id = None


_memory = MemoryLearningStore()


def reset() -> None:
    """Forget everything held by the module-global memory store (tests)."""
    global _memory
    _memory = MemoryLearningStore()


def store() -> LearningStore:
    if get_dalila_learning_settings().store == "memory":
        return _memory
    from modules.dalila_learning.adapters.sql import SqlLearningStore
    return SqlLearningStore()
