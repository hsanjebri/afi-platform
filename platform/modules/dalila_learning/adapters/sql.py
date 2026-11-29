"""PostgreSQL learning store (schema dalila_learning): the same rules as the memory adapter.

Every write of a night run first locks the single `claim` row and compares its token with the caller's
(`ClaimLost` otherwise), so a worker whose claim was taken over writes nothing.
"""
import json
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime

import psycopg.errors
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import ProgrammingError

from kernel.db import get_engine
from modules.dalila_learning.contract import (
    ClaimLost,
    Decision,
    Evidence,
    MappingScore,
    TermCounts,
)
from modules.dalila_learning.store import Candidate, RunRow

S = "dalila_learning"


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(f"schema {S} is not migrated: run python -m kernel.migrations upgrade") from None
        raise


def _decision(row) -> Decision:
    return Decision(id=row.id, kind=row.kind, term=row.term_normalized, concept_iri=row.concept_iri, at=row.at,
                    by=row.by, reason=row.reason, conversations=row.conversations, dates=row.dates,
                    audited=row.audited)


_DECISION_COLUMNS = "id, kind, term_normalized, concept_iri, at, by, reason, conversations, dates, audited"


def _snapshot(value) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(item) for item in (value or []))


class SqlLearningStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine

    @property
    def engine(self) -> Engine:
        return self._engine or get_engine()

    @contextmanager
    def _tx(self) -> Iterator[Connection]:
        with _migrated(), self.engine.begin() as conn:
            yield conn

    @staticmethod
    def _fence(conn: Connection, token: int) -> None:
        current = conn.execute(text(f"SELECT token FROM {S}.claim WHERE id = 1 FOR UPDATE")).scalar()
        if current != token:
            raise ClaimLost()

    @staticmethod
    def _record(conn: Connection, kind: str, row, now: datetime, by: str, reason: str) -> Decision:
        made = conn.execute(text(
            f"INSERT INTO {S}.decisions (kind, term_normalized, concept_iri, at, by, reason, conversations, dates)"
            f" VALUES (:kind, :term, :iri, :at, :by, :reason, :conv, :dates) RETURNING {_DECISION_COLUMNS}"),
            {"kind": kind, "term": row.term_normalized, "iri": row.concept_iri, "at": now, "by": by,
             "reason": reason, "conv": row.conversations, "dates": row.dates}).one()
        return _decision(made)

    # evidence
    def add_evidence(self, evidence: Evidence) -> bool:
        with self._tx() as conn:
            if conn.execute(text(f"SELECT 1 FROM {S}.blocked_terms WHERE term_normalized = :t"),
                            {"t": evidence.term_normalized}).first():
                return False
            done = conn.execute(text(
                f"INSERT INTO {S}.evidence (term_normalized, concept_iri, conversation_id, typed_date, seen_at)"
                " VALUES (:t, :iri, :cid, :d, :seen) ON CONFLICT (term_normalized, conversation_id) DO NOTHING"),
                {"t": evidence.term_normalized, "iri": evidence.concept_iri, "cid": evidence.conversation_id,
                 "d": evidence.typed_date, "seen": evidence.seen_at})
            return done.rowcount == 1

    def counts(self, terms: Sequence[str]) -> dict[str, TermCounts]:
        if not terms:
            return {}
        with self._tx() as conn:
            rows = conn.execute(text(
                f"SELECT term_normalized, concept_iri, conversation_id, typed_date FROM {S}.evidence"
                " WHERE term_normalized = ANY(:terms)"), {"terms": list(terms)}).all()
        grouped: dict[str, list] = {}
        for row in rows:
            grouped.setdefault(row.term_normalized, []).append(row)
        result: dict[str, TermCounts] = {}
        for term, mine in grouped.items():
            per_concept: dict[str, int] = {}
            for row in mine:
                per_concept[row.concept_iri] = per_concept.get(row.concept_iri, 0) + 1
            result[term] = TermCounts(conversations=len({r.conversation_id for r in mine}),
                                      dates=len({r.typed_date for r in mine}), per_concept=per_concept)
        return result

    def evidence_terms(self) -> list[str]:
        with self._tx() as conn:
            return [r[0] for r in conn.execute(text(
                f"SELECT DISTINCT term_normalized FROM {S}.evidence ORDER BY 1"))]

    def purge_evidence(self, before: date) -> int:
        with self._tx() as conn:
            return conn.execute(text(f"DELETE FROM {S}.evidence WHERE typed_date < :d"), {"d": before}).rowcount

    # synonyms
    def lookup(self, term: str, staged_run: str | None) -> list[str]:
        with self._tx() as conn:
            row = conn.execute(text(
                f"SELECT concept_iri FROM {S}.synonyms WHERE term_normalized = :t AND"
                " (state = 'published' OR (state = 'staged' AND run_id = CAST(:run AS text)))"),
                {"t": term, "run": staged_run}).first()
        return [row[0]] if row else []

    def published(self) -> dict[str, str]:
        with self._tx() as conn:
            return {r[0]: r[1] for r in conn.execute(text(
                f"SELECT term_normalized, concept_iri FROM {S}.synonyms WHERE state = 'published'"))}

    def known_terms(self) -> set[str]:
        with self._tx() as conn:
            return {r[0] for r in conn.execute(text(
                f"SELECT term_normalized FROM {S}.synonyms UNION SELECT term_normalized FROM {S}.blocked_terms"))}

    def withdraw(self, term: str, by: str, now: datetime) -> Decision | None:
        with self._tx() as conn:
            row = conn.execute(text(
                f"UPDATE {S}.synonyms SET state = 'withdrawn', decided_at = :now, decided_by = :by, reason = 'undo'"
                " WHERE term_normalized = :t AND state IN ('published', 'staged')"
                " RETURNING term_normalized, concept_iri, conversations, dates"),
                {"t": term, "by": by, "now": now}).first()
            if row is None:
                return None
            conn.execute(text(
                f"INSERT INTO {S}.blocked_terms (term_normalized, blocked_at, by, reason)"
                " VALUES (:t, :now, :by, 'undo') ON CONFLICT (term_normalized) DO NOTHING"),
                {"t": term, "by": by, "now": now})
            return self._record(conn, "withdrawn", row, now, by, "undo")

    # outbox
    def unaudited(self) -> list[Decision]:
        with self._tx() as conn:
            return [_decision(r) for r in conn.execute(text(
                f"SELECT {_DECISION_COLUMNS} FROM {S}.decisions WHERE NOT audited ORDER BY id"))]

    def mark_audited(self, ids: Sequence[int]) -> None:
        if not ids:
            return
        with self._tx() as conn:
            conn.execute(text(f"UPDATE {S}.decisions SET audited = true WHERE id = ANY(:ids)"), {"ids": list(ids)})

    # the night
    def claim(self, run_date: date) -> int:
        with self._tx() as conn:
            return conn.execute(text(
                f"INSERT INTO {S}.claim (id, token, run_date) VALUES (1, 1, :d)"
                f" ON CONFLICT (id) DO UPDATE SET token = {S}.claim.token + 1, run_date = EXCLUDED.run_date"
                " RETURNING token"), {"d": run_date}).scalar_one()

    def _run_row(self, row) -> RunRow:
        return RunRow(id=row.id, run_date=row.run_date, token=row.token, state=row.state,
                      baseline=MappingScore(unchanged=row.baseline_score, total=row.baseline_total,
                                            snapshot=_snapshot(row.baseline_snapshot)),
                      staged=row.staged, published=row.published, rejected=row.rejected)

    def get_run(self, run_date: date) -> RunRow | None:
        with self._tx() as conn:
            row = conn.execute(text(f"SELECT * FROM {S}.runs WHERE run_date = :d"), {"d": run_date}).first()
        return self._run_row(row) if row else None

    def save_run(self, run_date: date, token: int, baseline: MappingScore, now: datetime) -> str:
        run_id = uuid.uuid4().hex
        with self._tx() as conn:
            self._fence(conn, token)
            conn.execute(text(f"DELETE FROM {S}.synonyms WHERE state = 'staged'"))
            conn.execute(text(
                f"INSERT INTO {S}.runs (id, run_date, token, state, baseline_score, baseline_total,"
                " baseline_snapshot, started_at) VALUES (:id, :d, :tok, 'staged', :score, :total,"
                " CAST(:snap AS jsonb), :now) ON CONFLICT (run_date) DO UPDATE SET id = EXCLUDED.id,"
                f" token = EXCLUDED.token, state = 'staged', baseline_score = EXCLUDED.baseline_score,"
                " baseline_total = EXCLUDED.baseline_total, baseline_snapshot = EXCLUDED.baseline_snapshot,"
                " staged = 0, published = 0, rejected = 0, deferred_reason = NULL, started_at = EXCLUDED.started_at,"
                " finished_at = NULL"),
                {"id": run_id, "d": run_date, "tok": token, "score": baseline.unchanged, "total": baseline.total,
                 "snap": json.dumps([list(item) for item in baseline.snapshot]), "now": now})
        return run_id

    def adopt_run(self, run_id: str, token: int) -> None:
        with self._tx() as conn:
            self._fence(conn, token)
            conn.execute(text(f"UPDATE {S}.runs SET token = :tok, state = 'staged' WHERE id = :id"),
                         {"tok": token, "id": run_id})
            conn.execute(text(f"UPDATE {S}.synonyms SET token = :tok WHERE state = 'staged' AND run_id = :id"),
                         {"tok": token, "id": run_id})

    def stage(self, run_id: str, token: int, run_date: date, rows: Sequence[Candidate], now: datetime) -> int:
        with self._tx() as conn:
            self._fence(conn, token)
            added = 0
            for c in rows:
                if conn.execute(text(f"SELECT 1 FROM {S}.blocked_terms WHERE term_normalized = :t"),
                                {"t": c.term}).first():
                    continue
                added += conn.execute(text(
                    f"INSERT INTO {S}.synonyms (term_normalized, concept_iri, state, run_id, token, conversations,"
                    " dates, staged_at, run_date) VALUES (:t, :iri, 'staged', :run, :tok, :conv, :dates, :now, :d)"
                    " ON CONFLICT (term_normalized) DO NOTHING"),
                    {"t": c.term, "iri": c.concept_iri, "run": run_id, "tok": token, "conv": c.conversations,
                     "dates": c.dates, "now": now, "d": run_date}).rowcount
            conn.execute(text(f"UPDATE {S}.runs SET staged = :n WHERE id = :id"), {"n": added, "id": run_id})
            return added

    @staticmethod
    def _count_published(conn: Connection, run_date: date) -> int:
        return conn.execute(text(
            f"SELECT count(*) FROM {S}.synonyms WHERE run_date = :d AND state IN ('published', 'withdrawn')"),
            {"d": run_date}).scalar_one()

    def count_published(self, run_date: date) -> int:
        with self._tx() as conn:
            return self._count_published(conn, run_date)

    def reject(self, run_id: str, token: int, reason: str, now: datetime) -> list[Decision]:
        with self._tx() as conn:
            self._fence(conn, token)
            rows = conn.execute(text(
                f"UPDATE {S}.synonyms SET state = 'rejected', decided_at = :now, decided_by = 'system',"
                " reason = :reason WHERE state = 'staged' AND run_id = :id"
                " RETURNING term_normalized, concept_iri, conversations, dates"),
                {"now": now, "reason": reason, "id": run_id}).all()
            return [self._record(conn, "rejected", r, now, "system", reason)
                    for r in sorted(rows, key=lambda r: r.term_normalized)]

    def promote(self, run_id: str, token: int, run_date: date, max_publications: int,
                now: datetime) -> list[Decision]:
        with self._tx() as conn:
            self._fence(conn, token)
            room = max(0, max_publications - self._count_published(conn, run_date))
            mine = conn.execute(text(
                f"SELECT term_normalized, concept_iri, conversations, dates FROM {S}.synonyms"
                " WHERE state = 'staged' AND run_id = :id ORDER BY conversations DESC, term_normalized"),
                {"id": run_id}).all()
            blocked = {r[0] for r in conn.execute(text(f"SELECT term_normalized FROM {S}.blocked_terms"))}
            out = []
            for row in mine:
                if row.term_normalized in blocked or room <= 0:
                    conn.execute(text(f"DELETE FROM {S}.synonyms WHERE term_normalized = :t"),
                                 {"t": row.term_normalized})
                    continue
                conn.execute(text(
                    f"UPDATE {S}.synonyms SET state = 'published', decided_at = :now, decided_by = 'system',"
                    " reason = 'evidence' WHERE term_normalized = :t"), {"now": now, "t": row.term_normalized})
                room -= 1
                out.append(self._record(conn, "published", row, now, "system", "evidence"))
            return out

    def complete_run(self, run_id: str, token: int, published: int, rejected: int, now: datetime) -> None:
        with self._tx() as conn:
            self._fence(conn, token)
            conn.execute(text(
                f"UPDATE {S}.runs SET state = 'completed', published = :p, rejected = :r, finished_at = :now"
                " WHERE id = :id"), {"p": published, "r": rejected, "now": now, "id": run_id})

    def defer_run(self, run_id: str, token: int, reason: str, now: datetime) -> None:
        with self._tx() as conn:
            self._fence(conn, token)
            conn.execute(text(
                f"UPDATE {S}.runs SET state = 'deferred', deferred_reason = :reason, finished_at = :now"
                " WHERE id = :id"), {"reason": reason, "now": now, "id": run_id})

    def ping(self) -> None:
        with self._tx() as conn:
            conn.execute(text(f"SELECT 1 FROM {S}.claim LIMIT 1"))
