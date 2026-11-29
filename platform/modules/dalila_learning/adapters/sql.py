"""dalila_learning on PostgreSQL (Core, bound parameters only).

Every fenced write opens a transaction that first locks the `night_lock` row (`FOR SHARE`, `FOR UPDATE` for
the release) and compares token and run id with the claim, else it raises `Fenced` and writes nothing. A takeover
is an `UPDATE` of that row, so it waits for the share locks of the writes of the old claim: no write of an old
claim can land after a takeover.
"""
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy import Connection, Engine
from sqlalchemy.dialects.postgresql import JSONB, insert

from kernel.db import get_engine
from modules.dalila_learning.contract import SCHEMA, ConceptRef, Fenced, NotPublished, Synonym, SynonymNotFound
from modules.dalila_learning.store import (
    EVALUATION_REGRESSED,
    Claim,
    ConceptEvidence,
    Decision,
    NewRecord,
    TermEvidence,
)

metadata = sa.MetaData(schema=SCHEMA)


def _ts() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


evidence = sa.Table(
    "evidence", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
    sa.Column("term", sa.String(40), nullable=False),
    sa.Column("kind", sa.String(16), nullable=False),
    sa.Column("code", sa.Integer, nullable=False),
    sa.Column("conversation_ref", sa.CHAR(32), nullable=False),
    sa.Column("observed_at", _ts(), nullable=False),
    sa.Column("observed_on", sa.Date, nullable=False),
)
synonyms = sa.Table(
    "synonyms", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
    sa.Column("term", sa.String(40), nullable=False),
    sa.Column("kind", sa.String(16), nullable=False),
    sa.Column("code", sa.Integer, nullable=False),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("reason", sa.String(64), nullable=True),
    sa.Column("conversations", sa.Integer, nullable=False),
    sa.Column("dates", sa.Integer, nullable=False),
    sa.Column("consistency", sa.String(16), nullable=False),
    sa.Column("run_date", sa.Date, nullable=False),
    sa.Column("run_id", sa.BigInteger, nullable=True),
    sa.Column("token", sa.BigInteger, nullable=True),
    sa.Column("published_on", sa.Date, nullable=True),
    sa.Column("decided_at", _ts(), nullable=True),
    sa.Column("withdrawn_at", _ts(), nullable=True),
    sa.Column("withdrawn_by", sa.String(100), nullable=True),
)
decisions = sa.Table(
    "decisions", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
    sa.Column("target", sa.String(64), nullable=False),
    sa.Column("action", sa.String(64), nullable=False),
    sa.Column("at", _ts(), nullable=False),
    sa.Column("actor", sa.String(100), nullable=False),
    sa.Column("actor_kind", sa.String(16), nullable=False),
    sa.Column("details", JSONB, nullable=False),
    sa.Column("dedupe_key", sa.String(200), nullable=False),
    sa.Column("audited", sa.Boolean, nullable=False, server_default=sa.false()),
)
runs = sa.Table(
    "runs", metadata,
    sa.Column("run_id", sa.BigInteger, primary_key=True, autoincrement=True),
    sa.Column("run_date", sa.Date, nullable=False),
    sa.Column("token", sa.BigInteger, nullable=False),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("started_at", _ts(), nullable=False),
    sa.Column("finished_at", _ts(), nullable=True),
    sa.Column("baseline", sa.String(32), nullable=True),
    sa.Column("report", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
)
night_lock = sa.Table(
    "night_lock", metadata,
    sa.Column("id", sa.SmallInteger, primary_key=True, autoincrement=False),
    sa.Column("run_id", sa.BigInteger, nullable=True),
    sa.Column("token", sa.BigInteger, nullable=False, server_default="0"),
    sa.Column("claimed_at", _ts(), nullable=True),
)

_LIVE = ("staged", "published")


def _synonym(row) -> Synonym:
    return Synonym(id=row.id, term=row.term, concept=ConceptRef(kind=row.kind, code=row.code), status=row.status,
                   reason=row.reason, conversations=row.conversations, dates=row.dates,
                   consistency=row.consistency, run_date=row.run_date, published_on=row.published_on,
                   decided_at=row.decided_at, withdrawn_at=row.withdrawn_at, withdrawn_by=row.withdrawn_by)


def _decision(row) -> Decision:
    return Decision(id=row.id, target=row.target, action=row.action, at=row.at, actor=row.actor,
                    actor_kind=row.actor_kind, details=dict(row.details), dedupe_key=row.dedupe_key,
                    audited=row.audited)


def _decision_values(decision: Decision) -> dict:
    return {"target": decision.target, "action": decision.action, "at": decision.at, "actor": decision.actor,
            "actor_kind": decision.actor_kind, "details": decision.details, "dedupe_key": decision.dedupe_key,
            "audited": False}


def _store_decision(conn: Connection, decision: Decision) -> Decision:
    """Inserts the decision, or returns the stored one with the same dedupe key."""
    inserted = conn.execute(
        insert(decisions).values(**_decision_values(decision))
        .on_conflict_do_nothing(index_elements=["dedupe_key"]).returning(*decisions.c)).first()
    if inserted is None:
        inserted = conn.execute(sa.select(decisions).where(decisions.c.dedupe_key == decision.dedupe_key)).one()
    return _decision(inserted)


class SqlLearningStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine

    def _eng(self) -> Engine:
        if self._engine is None:
            self._engine = get_engine()
        return self._engine

    @contextmanager
    def _fenced(self, claim: Claim, exclusive: bool = False) -> Iterator[Connection]:
        with self._eng().begin() as conn:
            query = sa.select(night_lock.c.token, night_lock.c.run_id).where(night_lock.c.id == 1)
            row = conn.execute(query.with_for_update() if exclusive else query.with_for_update(read=True)).one()
            if row.token != claim.token or row.run_id != claim.run_id:
                raise Fenced(f"claim {claim.run_id}/{claim.token} is no longer current")
            yield conn

    # -- unfenced
    def add_evidence(self, term: str, concept: ConceptRef, conversation_ref: str, observed_at: datetime,
                     observed_on: date) -> bool:
        blocked = sa.exists().where(sa.and_(synonyms.c.term == term, synonyms.c.status == "withdrawn"))
        select = sa.select(sa.literal(term), sa.literal(concept.kind), sa.literal(concept.code),
                           sa.literal(conversation_ref), sa.literal(observed_at, _ts()),
                           sa.literal(observed_on, sa.Date)).where(~blocked)
        statement = (insert(evidence)
                     .from_select(["term", "kind", "code", "conversation_ref", "observed_at", "observed_on"], select)
                     .on_conflict_do_nothing(constraint="uq_evidence_term_conversation").returning(evidence.c.id))
        with self._eng().begin() as conn:
            return conn.execute(statement).first() is not None

    def purge_evidence(self, before: datetime) -> int:
        with self._eng().begin() as conn:
            return conn.execute(sa.delete(evidence).where(evidence.c.observed_at < before)).rowcount

    def term_evidence(self) -> list[TermEvidence]:
        query = (sa.select(evidence.c.term, evidence.c.kind, evidence.c.code, sa.func.count().label("n"),
                           sa.func.count(sa.distinct(evidence.c.observed_on)).label("d"))
                 .group_by(evidence.c.term, evidence.c.kind, evidence.c.code)
                 .order_by(evidence.c.term, evidence.c.kind, evidence.c.code))
        with self._eng().connect() as conn:
            rows = conn.execute(query).all()
        grouped: dict[str, dict[ConceptRef, ConceptEvidence]] = {}
        for row in rows:
            grouped.setdefault(row.term, {})[ConceptRef(kind=row.kind, code=row.code)] = ConceptEvidence(row.n, row.d)
        return [TermEvidence(term=term, total_conversations=sum(c.conversations for c in by.values()), by_concept=by)
                for term, by in grouped.items()]

    def blocked_terms(self) -> set[str]:
        with self._eng().connect() as conn:
            return set(conn.execute(sa.select(synonyms.c.term).where(synonyms.c.status == "withdrawn")).scalars())

    def _by_status(self, statuses: tuple[str, ...]) -> dict[str, Synonym]:
        with self._eng().connect() as conn:
            rows = conn.execute(sa.select(synonyms).where(synonyms.c.status.in_(statuses))
                                .order_by(synonyms.c.id)).all()
        return {row.term: _synonym(row) for row in rows}

    def live(self) -> dict[str, Synonym]:
        return self._by_status(_LIVE)

    def published(self) -> dict[str, Synonym]:
        return self._by_status(("published",))

    def published_on(self, day: date) -> int:
        query = sa.select(sa.func.count()).where(sa.and_(synonyms.c.status == "published",
                                                         synonyms.c.published_on == day))
        with self._eng().connect() as conn:
            return conn.execute(query).scalar_one()

    def record_for(self, term: str, concept: ConceptRef) -> Synonym | None:
        query = sa.select(synonyms).where(sa.and_(synonyms.c.term == term, synonyms.c.kind == concept.kind,
                                                  synonyms.c.code == concept.code))
        with self._eng().connect() as conn:
            row = conn.execute(query).first()
        return _synonym(row) if row else None

    def get(self, synonym_id: int) -> Synonym | None:
        with self._eng().connect() as conn:
            row = conn.execute(sa.select(synonyms).where(synonyms.c.id == synonym_id)).first()
        return _synonym(row) if row else None

    def list_records(self, status: str | None, limit: int) -> list[Synonym]:
        query = sa.select(synonyms).order_by(synonyms.c.id.desc()).limit(limit)
        if status is not None:
            query = query.where(synonyms.c.status == status)
        with self._eng().connect() as conn:
            return [_synonym(row) for row in conn.execute(query)]

    def withdraw(self, synonym_id: int, by: str, at: datetime, decision: Decision) -> Synonym:
        with self._eng().begin() as conn:
            row = conn.execute(sa.select(synonyms).where(synonyms.c.id == synonym_id).with_for_update()).first()
            if row is None:
                raise SynonymNotFound(str(synonym_id))
            if row.status != "published":
                raise NotPublished(str(synonym_id))
            updated = conn.execute(sa.update(synonyms).where(synonyms.c.id == synonym_id)
                                   .values(status="withdrawn", withdrawn_at=at, withdrawn_by=by)
                                   .returning(*synonyms.c)).one()
            _store_decision(conn, decision)
            return _synonym(updated)

    def unaudited_decisions(self) -> list[Decision]:
        with self._eng().connect() as conn:
            return [_decision(row) for row in conn.execute(
                sa.select(decisions).where(decisions.c.audited.is_(False)).order_by(decisions.c.id))]

    def mark_audited(self, decision_id: int) -> None:
        with self._eng().begin() as conn:
            conn.execute(sa.update(decisions).where(decisions.c.id == decision_id).values(audited=True))

    def completed_report(self, run_date: date) -> dict | None:
        query = sa.select(runs.c.report).where(sa.and_(runs.c.run_date == run_date, runs.c.status == "completed"))
        with self._eng().connect() as conn:
            return conn.execute(query).scalar()

    # -- claim and fenced
    def claim(self, run_date: date, now: datetime, stale_after: timedelta) -> Claim | None:
        with self._eng().begin() as conn:
            run_id = conn.execute(sa.insert(runs).values(run_date=run_date, token=0, status="running",
                                                         started_at=now).returning(runs.c.run_id)).scalar_one()
            token = conn.execute(
                sa.update(night_lock)
                .where(sa.and_(night_lock.c.id == 1,
                               sa.or_(night_lock.c.run_id.is_(None), night_lock.c.claimed_at < now - stale_after)))
                .values(token=night_lock.c.token + 1, run_id=run_id, claimed_at=now)
                .returning(night_lock.c.token)).scalar()
            if token is None:
                conn.rollback()                       # the lock is held by a live claim: no run row either
                return None
            conn.execute(sa.update(runs).where(runs.c.run_id == run_id).values(token=token))
            return Claim(run_id, token)

    def adopt_staged(self, claim: Claim) -> str | None:
        with self._fenced(claim) as conn:
            orphans = conn.execute(
                sa.select(synonyms.c.id, synonyms.c.run_id)
                .where(sa.and_(synonyms.c.status == "staged", synonyms.c.run_id != claim.run_id))
                .with_for_update()).all()
            if not orphans:
                return None
            baseline = conn.execute(
                sa.select(runs.c.baseline)
                .where(sa.and_(runs.c.run_id.in_({o.run_id for o in orphans}), runs.c.baseline.is_not(None)))
                .order_by(runs.c.run_id.desc()).limit(1)).scalar()
            conn.execute(sa.update(synonyms).where(synonyms.c.id.in_([o.id for o in orphans]))
                         .values(run_id=claim.run_id, token=claim.token))
            if baseline is not None:
                conn.execute(sa.update(runs).where(runs.c.run_id == claim.run_id).values(baseline=baseline))
            return baseline

    def _insert_record(self, conn: Connection, run_date: date, new: NewRecord, status: str, at: datetime | None,
                       claim: Claim | None) -> bool:
        statement = (insert(synonyms).values(
            term=new.term, kind=new.concept.kind, code=new.concept.code, status=status, reason=new.reason,
            conversations=new.conversations, dates=new.dates, consistency=new.consistency, run_date=run_date,
            run_id=claim.run_id if claim else None, token=claim.token if claim else None, decided_at=at)
            .on_conflict_do_nothing(constraint="uq_synonyms_term_concept").returning(synonyms.c.id))
        return conn.execute(statement).first() is not None

    def stage(self, claim: Claim, records: list[NewRecord], rejections: list[NewRecord],
              decisions_: list[Decision], baseline: str) -> int:
        with self._fenced(claim) as conn:
            run_date = conn.execute(sa.select(runs.c.run_date).where(runs.c.run_id == claim.run_id)).scalar_one()
            at_by_term = {d.target: d.at for d in decisions_}
            blocked = set(conn.execute(sa.select(synonyms.c.term).where(synonyms.c.status == "withdrawn")).scalars())
            live = set(conn.execute(sa.select(synonyms.c.term).where(synonyms.c.status.in_(_LIVE))).scalars())
            staged = 0
            for new in records:
                if new.term in blocked or new.term in live:
                    continue
                if self._insert_record(conn, run_date, new, "staged", at_by_term.get(new.term), claim):
                    live.add(new.term)
                    staged += 1
            for new in rejections:
                self._insert_record(conn, run_date, new, "rejected", at_by_term.get(new.term), None)
            for decision in decisions_:
                _store_decision(conn, decision)
            conn.execute(sa.update(runs).where(runs.c.run_id == claim.run_id).values(baseline=baseline))
            return staged

    def staged_view(self, claim: Claim) -> dict[str, ConceptRef]:
        with self._fenced(claim) as conn:
            rows = conn.execute(sa.select(synonyms.c.term, synonyms.c.kind, synonyms.c.code).where(sa.and_(
                synonyms.c.status == "staged", synonyms.c.run_id == claim.run_id,
                synonyms.c.token == claim.token)).order_by(synonyms.c.id)).all()
        return {row.term: ConceptRef(kind=row.kind, code=row.code) for row in rows}

    def settle(self, claim: Claim, publish: bool, room: int, decisions_: list[Decision]) -> tuple[int, int]:
        with self._fenced(claim) as conn:
            run_date = conn.execute(sa.select(runs.c.run_date).where(runs.c.run_id == claim.run_id)).scalar_one()
            mine = conn.execute(
                sa.select(synonyms.c.id, synonyms.c.term)
                .where(sa.and_(synonyms.c.status == "staged", synonyms.c.run_id == claim.run_id,
                               synonyms.c.token == claim.token))
                .order_by(synonyms.c.conversations.desc(), synonyms.c.term).with_for_update()).all()
            by_term = {d.target: d for d in decisions_}
            dropped = 0
            if publish:
                keep = mine[:max(room, 0)]
                trimmed = [r.id for r in mine[len(keep):]]
                if trimmed:
                    conn.execute(sa.delete(synonyms).where(synonyms.c.id.in_(trimmed)))
                dropped = len(trimmed)
                values = {"status": "published", "published_on": run_date, "run_id": None, "token": None}
            else:
                keep = mine
                values = {"status": "rejected", "reason": EVALUATION_REGRESSED, "run_id": None, "token": None}
            for row in keep:
                decision = by_term.get(row.term)
                conn.execute(sa.update(synonyms).where(synonyms.c.id == row.id)
                             .values(**values, **({"decided_at": decision.at} if decision else {})))
                if decision is not None:
                    _store_decision(conn, decision)
            return len(keep), dropped

    def add_decision(self, claim: Claim, decision: Decision) -> Decision:
        with self._fenced(claim) as conn:
            return _store_decision(conn, decision)

    def finish(self, claim: Claim, status: str, report_json: str, at: datetime) -> None:
        with self._fenced(claim) as conn:
            conn.execute(sa.update(runs).where(runs.c.run_id == claim.run_id)
                         .values(status=status, report=json.loads(report_json), finished_at=at))

    def release(self, claim: Claim) -> None:
        with self._fenced(claim, exclusive=True) as conn:
            conn.execute(sa.update(night_lock).where(night_lock.c.id == 1).values(run_id=None))
