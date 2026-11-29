"""In-memory learning store: the same rules as the SQL one, for tests and local runs."""
import threading
from collections.abc import Sequence
from datetime import date

from modules.dalila_learning.contract import Evidence, TermCounts


class MemoryLearningStore:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.evidence: dict[tuple[str, str], Evidence] = {}

    def add_evidence(self, evidence: Evidence) -> bool:
        with self.lock:
            key = (evidence.term_normalized, evidence.conversation_id)
            if key in self.evidence:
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

    def purge_evidence(self, before: date) -> int:
        with self.lock:
            old = [key for key, e in self.evidence.items() if e.typed_date < before]
            for key in old:
                del self.evidence[key]
        return len(old)

    def ping(self) -> None:
        return None
