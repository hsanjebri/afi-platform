"""dalila_sources on PostgreSQL: the module's own engine and the SQL store (Core, bound parameters only).

The engine hides bound values and drops every log record below INFO, because DEBUG records of an engine carry
result rows and what this module stores is fetched text.
"""
import logging
import threading
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.exc import IntegrityError

from kernel.config import get_settings
from modules.dalila_sources.contract import (
    SCHEMA,
    DecisionConflict,
    DocumentDetail,
    DocumentNotFound,
    DocumentSummary,
    GateFinding,
    RunItem,
    RunReport,
    SourceSpec,
    SourceStatus,
)
from modules.dalila_sources.store import (
    SUCCESS_OUTCOMES,
    DocumentExists,
    IndexState,
    check_decision_allowed,
    document_detail,
    document_summary,
    finding_codes,
    new_id,
    url_sha256,
    source_status,
)

ENGINE_LOGGING_NAME = "dalila_sources"
POOL_SIZE = 5
MAX_OVERFLOW = 2
POOL_TIMEOUT_S = 30
CONNECT_TIMEOUT_S = 10
RUN_LOCK_KEY = 0x44414C494C41  # advisory lock key of the one-run-at-a-time lock ("DALILA")

metadata = sa.MetaData(schema=SCHEMA)


def _ts() -> sa.types.TypeEngine:
    return sa.DateTime(timezone=True)


sources = sa.Table(
    "sources", metadata,
    sa.Column("id", sa.Text, primary_key=True),
    sa.Column("url", sa.Text, nullable=False),
    sa.Column("kind", sa.Text, nullable=False),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("level", sa.Text, nullable=False),
    sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
    sa.Column("current_document_id", UUID(as_uuid=False), nullable=True),
    sa.Column("retrieval_state", sa.Text, nullable=False, server_default="absent"),
    sa.Column("indexed_fingerprint", sa.CHAR(64), nullable=True),
    sa.Column("indexed_document_id", UUID(as_uuid=False), nullable=True),
    sa.Column("indexed_at", _ts(), nullable=True),
    sa.Column("blocked_fingerprint", sa.CHAR(64), nullable=True),
    sa.Column("last_outcome", sa.Text, nullable=True),
    sa.Column("last_reason", sa.Text, nullable=True),
    sa.Column("last_retrieval", sa.Text, nullable=True),
    sa.Column("last_http_status", sa.Integer, nullable=True),
    sa.Column("last_run_at", _ts(), nullable=True),
    sa.Column("last_success_at", _ts(), nullable=True),
    sa.Column("consecutive_failures", sa.Integer, nullable=False, server_default="0"),
    sa.Column("updated_at", _ts(), nullable=False),
)
documents = sa.Table(
    "documents", metadata,
    sa.Column("id", UUID(as_uuid=False), primary_key=True),
    sa.Column("source_id", sa.Text, sa.ForeignKey(f"{SCHEMA}.sources.id"), nullable=False),
    sa.Column("fetched_url", sa.Text, nullable=False),
    sa.Column("fetched_url_sha256", sa.CHAR(64), nullable=False),
    sa.Column("body_sha256", sa.CHAR(64), nullable=False),
    sa.Column("content_sha256", sa.CHAR(64), nullable=False),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("source_text", sa.Text, nullable=True),
    sa.Column("char_count", sa.Integer, nullable=False),
    sa.Column("fetched_at", _ts(), nullable=False),
    sa.Column("final_url", sa.Text, nullable=False),
    sa.Column("gate_version", sa.Text, nullable=False),
    sa.Column("findings", JSONB, nullable=False),
    sa.Column("state", sa.Text, nullable=False),
    sa.Column("review_round", sa.Integer, nullable=False, server_default="1"),
    sa.Column("open_findings", JSONB, nullable=False),
    sa.UniqueConstraint("source_id", "fetched_url_sha256", "body_sha256", name="uq_documents_source_url_body"),
)
decisions = sa.Table(
    "decisions", metadata,
    sa.Column("id", UUID(as_uuid=False), primary_key=True),
    sa.Column("document_id", UUID(as_uuid=False), sa.ForeignKey(f"{SCHEMA}.documents.id"), nullable=False),
    sa.Column("review_round", sa.Integer, nullable=False),
    sa.Column("decision", sa.Text, nullable=False),
    sa.Column("findings", JSONB, nullable=False),
    sa.Column("decided_by", sa.Text, nullable=False),
    sa.Column("decided_at", _ts(), nullable=False),
    sa.Column("audit_event_id", sa.Text, nullable=False),
)
runs = sa.Table(
    "runs", metadata,
    sa.Column("id", UUID(as_uuid=False), primary_key=True),
    sa.Column("trigger", sa.Text, nullable=False),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("error", sa.Text, nullable=True),
    sa.Column("started_at", _ts(), nullable=False),
    sa.Column("finished_at", _ts(), nullable=True),
    sa.Column("counts", JSONB, nullable=False),
)
run_items = sa.Table(
    "run_items", metadata,
    sa.Column("run_id", UUID(as_uuid=False), sa.ForeignKey(f"{SCHEMA}.runs.id"), primary_key=True),
    sa.Column("position", sa.Integer, primary_key=True),
    sa.Column("source_id", sa.Text, nullable=False),
    sa.Column("outcome", sa.Text, nullable=True),
    sa.Column("reason", sa.Text, nullable=True),
    sa.Column("retrieval", sa.Text, nullable=False),
    sa.Column("http_status", sa.Integer, nullable=True),
    sa.Column("bytes_read", sa.Integer, nullable=False),
    sa.Column("document_id", UUID(as_uuid=False), nullable=True),
    sa.Column("duration_ms", sa.Integer, nullable=False),
    sa.Column("error_type", sa.Text, nullable=True),
)


class _InfoAndAbove(logging.Filter):
    """Drops every record below INFO: DEBUG records of an engine carry result rows (fetched text)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= logging.INFO


def _quiet_engine_logger() -> None:
    """Filter on this module's engine logger, once; applies before propagation, whatever level is set."""
    engine_logger = logging.getLogger(f"sqlalchemy.engine.Engine.{ENGINE_LOGGING_NAME}")
    if not any(isinstance(f, _InfoAndAbove) for f in engine_logger.filters):
        engine_logger.addFilter(_InfoAndAbove())


def make_engine(url: str | None = None) -> Engine:
    """The module's own engine: no bound value or result row is ever logged."""
    _quiet_engine_logger()
    return create_engine(
        url or get_settings().database_url,
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_timeout=POOL_TIMEOUT_S,
        pool_pre_ping=True,
        hide_parameters=True,
        logging_name=ENGINE_LOGGING_NAME,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
    )


def _rows(result) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in result]


class SqlSourcesStore:
    def __init__(self, engine: Engine | None = None) -> None:
        self._engine = engine or make_engine()
        self._held = False
        self._held_lock = threading.Lock()
        self._fail_commit = False

    # ---- lock -------------------------------------------------------------------------------------------------
    @contextmanager
    def run_lock(self) -> Iterator[bool]:
        """Session advisory lock on a dedicated connection held for the block; False when another holds it."""
        conn = self._engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        try:
            got = bool(conn.execute(sa.text("SELECT pg_try_advisory_lock(:k)"), {"k": RUN_LOCK_KEY}).scalar())
        except BaseException:
            conn.invalidate()
            conn.close()
            raise
        if not got:
            conn.close()
            yield False
            return
        with self._held_lock:
            self._held = True
        try:
            yield True
        finally:
            with self._held_lock:
                self._held = False
            try:
                released = bool(conn.execute(sa.text("SELECT pg_advisory_unlock(:k)"), {"k": RUN_LOCK_KEY}).scalar())
            except Exception:
                released = False
            if not released:
                conn.invalidate()  # closing the session releases the lock
            conn.close()

    def lock_held(self) -> bool:
        with self._held_lock:
            return self._held

    # ---- runs -------------------------------------------------------------------------------------------------
    def start_run(self, trigger, at, status="failed", error=None) -> str:
        run_id = new_id()
        with self._engine.begin() as conn:
            conn.execute(runs.insert().values(id=run_id, trigger=trigger, status=status, error=error,
                                              started_at=at, finished_at=None, counts={}))
        return run_id

    def add_item(self, run_id: str, item: RunItem) -> None:
        with self._engine.begin() as conn:
            nxt = conn.execute(sa.select(sa.func.coalesce(sa.func.max(run_items.c.position), -1) + 1)
                               .where(run_items.c.run_id == run_id)).scalar_one()
            conn.execute(run_items.insert().values(run_id=run_id, position=nxt, **item.model_dump()))

    def finish_run(self, run_id, status, error, at, counts: Mapping[str, int]) -> None:
        with self._engine.begin() as conn:
            conn.execute(runs.update().where(runs.c.id == run_id)
                         .values(status=status, error=error, finished_at=at, counts=dict(counts)))

    def list_runs(self, limit: int) -> list[RunReport]:
        with self._engine.connect() as conn:
            rows = _rows(conn.execute(sa.select(runs).order_by(runs.c.started_at.desc(), runs.c.id).limit(limit)))
            ids = [r["id"] for r in rows]
            items: dict[str, list[RunItem]] = {i: [] for i in ids}
            if ids:
                for r in _rows(conn.execute(sa.select(run_items).where(run_items.c.run_id.in_(ids))
                                            .order_by(run_items.c.run_id, run_items.c.position))):
                    items[str(r["run_id"])].append(RunItem(**{k: r[k] for k in RunItem.model_fields}))
        return [RunReport(**{k: r[k] for k in ("trigger", "status", "error", "started_at", "finished_at", "counts")},
                          id=str(r["id"]), items=items[str(r["id"])]) for r in rows]

    # ---- sources ----------------------------------------------------------------------------------------------
    @staticmethod
    def _pending_values() -> dict[str, Any]:
        """retrieval_state after a change that retrieval must stop reflecting: pending unless nothing is held."""
        return {"retrieval_state": sa.case((sources.c.retrieval_state == "absent", "absent"),
                                           else_="withdrawal_pending")}

    def upsert_sources(self, specs: Sequence[SourceSpec], at: datetime) -> None:
        with self._engine.begin() as conn:
            for spec in specs:
                row = conn.execute(sa.select(sources.c.url).where(sources.c.id == spec.id).with_for_update()).first()
                if row is None:
                    conn.execute(sources.insert().values(id=spec.id, url=spec.url, kind=spec.kind, title=spec.title,
                                                         level=spec.level, active=True, updated_at=at))
                    continue
                values: dict[str, Any] = dict(kind=spec.kind, title=spec.title, level=spec.level, active=True,
                                              updated_at=at)
                if row[0] != spec.url:
                    values.update(url=spec.url, current_document_id=None, **self._pending_values())
                conn.execute(sources.update().where(sources.c.id == spec.id).values(**values))

    def deactivate_missing(self, active_ids: Collection[str], at: datetime) -> list[str]:
        keep = list(active_ids)
        with self._engine.begin() as conn:
            missing = sa.not_(sources.c.id.in_(keep)) if keep else sa.true()
            changed = [r[0] for r in conn.execute(
                sa.select(sources.c.id).where(missing, sources.c.active).order_by(sources.c.id).with_for_update())]
            conn.execute(sources.update().where(missing).values(active=False, updated_at=at,
                                                                **self._pending_values()))
        return changed

    # ---- documents --------------------------------------------------------------------------------------------
    def find_document(self, source_id: str, fetched_url: str, body_sha256: str) -> DocumentDetail | None:
        with self._engine.connect() as conn:
            row = conn.execute(sa.select(documents.c.id).where(
                documents.c.source_id == source_id, documents.c.fetched_url_sha256 == url_sha256(fetched_url),
                documents.c.fetched_url == fetched_url, documents.c.body_sha256 == body_sha256)).first()
            return None if row is None else self._detail(conn, str(row[0]))

    def insert_document(self, *, source_id, fetched_url, body_sha256, content_sha256, text, source_text,
                        fetched_at, final_url, gate_version, findings: Sequence[GateFinding], state,
                        open_findings: Sequence[str]) -> str:
        doc_id = new_id()
        try:
            with self._engine.begin() as conn:
                conn.execute(documents.insert().values(
                    id=doc_id, source_id=source_id, fetched_url=fetched_url, fetched_url_sha256=url_sha256(fetched_url),
                    body_sha256=body_sha256, content_sha256=content_sha256, text=text, source_text=source_text, char_count=len(text),
                    fetched_at=fetched_at, final_url=final_url, gate_version=gate_version,
                    findings=[f.model_dump() for f in findings], state=state, review_round=1,
                    open_findings=list(open_findings)))
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint == "uq_documents_source_url_body":
                raise DocumentExists("document exists") from None
            if constraint and "source_id_fkey" in constraint:
                raise KeyError(source_id) from None
            raise
        return doc_id

    def _lock_doc_and_source(self, conn: Connection, document_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Source row first, then the document row, both locked: the order every writer of this module uses."""
        source_id = conn.execute(sa.select(documents.c.source_id).where(documents.c.id == document_id)).scalar()
        if source_id is None:
            raise KeyError(document_id)
        src = _rows(conn.execute(sa.select(sources).where(sources.c.id == source_id).with_for_update()))[0]
        doc = _rows(conn.execute(sa.select(documents).where(documents.c.id == document_id).with_for_update()))[0]
        return doc, src

    def _withdraw_if_current_and_not_ready(self, conn: Connection, doc: dict[str, Any], src: dict[str, Any],
                                           new_state: str) -> None:
        if src["current_document_id"] is not None and str(src["current_document_id"]) == str(doc["id"]) \
                and new_state != "ready":
            conn.execute(sources.update().where(sources.c.id == src["id"]).values(**self._pending_values()))

    def set_version_state(self, document_id, state, findings: Sequence[GateFinding], gate_version, source_text) -> None:
        with self._engine.begin() as conn:
            doc, src = self._lock_doc_and_source(conn, document_id)
            values: dict[str, Any] = dict(state=state, findings=[f.model_dump() for f in findings],
                                          gate_version=gate_version,
                                          open_findings=finding_codes(findings) if state == "flagged" else [])
            if source_text is not None:
                values["source_text"] = source_text
            conn.execute(documents.update().where(documents.c.id == document_id).values(**values))
            self._withdraw_if_current_and_not_ready(conn, doc, src, state)

    def reflag(self, document_id: str, open_findings: Sequence[str]) -> int:
        with self._engine.begin() as conn:
            doc, src = self._lock_doc_and_source(conn, document_id)
            rnd = doc["review_round"] + 1
            conn.execute(documents.update().where(documents.c.id == document_id)
                         .values(state="flagged", review_round=rnd, open_findings=list(open_findings)))
            self._withdraw_if_current_and_not_ready(conn, doc, src, "flagged")
            return rnd

    def set_current(self, source_id: str, document_id: str | None) -> None:
        with self._engine.begin() as conn:
            src = conn.execute(sa.select(sources.c.id).where(sources.c.id == source_id).with_for_update()).first()
            if src is None:
                raise KeyError(source_id)
            state = None
            if document_id is not None:
                row = conn.execute(sa.select(documents.c.source_id, documents.c.state)
                                   .where(documents.c.id == document_id)).first()
                if row is None:
                    raise KeyError(document_id)
                if row[0] != source_id:
                    raise ValueError("document belongs to another source")
                state = row[1]
            values: dict[str, Any] = dict(current_document_id=document_id)
            if state != "ready":
                values.update(self._pending_values())
            conn.execute(sources.update().where(sources.c.id == source_id).values(**values))

    # ---- retrieval bookkeeping --------------------------------------------------------------------------------
    def _update_source(self, source_id: str, **values: Any) -> None:
        with self._engine.begin() as conn:
            if conn.execute(sources.update().where(sources.c.id == source_id).values(**values)).rowcount == 0:
                raise KeyError(source_id)

    @staticmethod
    def _present_unless_pending() -> Any:
        return sa.case((sources.c.retrieval_state == "withdrawal_pending", "withdrawal_pending"), else_="present")

    def mark_index_attempt(self, source_id: str) -> None:
        self._update_source(source_id, retrieval_state=self._present_unless_pending(), indexed_fingerprint=None)

    def mark_indexed(self, source_id: str, document_id: str, fingerprint: str, at: datetime) -> None:
        self._update_source(source_id, retrieval_state=self._present_unless_pending(),
                            indexed_fingerprint=fingerprint, indexed_document_id=document_id, indexed_at=at,
                            blocked_fingerprint=None)

    def mark_withdrawal_pending(self, source_id: str) -> None:
        self._update_source(source_id, **self._pending_values())

    def mark_absent(self, source_id: str) -> None:
        self._update_source(source_id, retrieval_state="absent", indexed_fingerprint=None,
                            indexed_document_id=None, indexed_at=None)

    def mark_blocked(self, source_id: str, fingerprint: str | None) -> None:
        self._update_source(source_id, blocked_fingerprint=fingerprint)

    def get_index_state(self, source_id: str) -> IndexState | None:
        with self._engine.connect() as conn:
            row = conn.execute(sa.select(sources.c.retrieval_state, sources.c.indexed_fingerprint,
                                         sources.c.indexed_document_id, sources.c.blocked_fingerprint)
                               .where(sources.c.id == source_id)).first()
        if row is None:
            return None
        return IndexState(row[0], row[1], None if row[2] is None else str(row[2]), row[3])

    def record_outcome(self, source_id, outcome, reason, retrieval, http_status, at) -> None:
        values: dict[str, Any] = dict(last_outcome=outcome, last_reason=reason, last_retrieval=retrieval,
                                      last_http_status=http_status, last_run_at=at, updated_at=at)
        if outcome in SUCCESS_OUTCOMES:
            values.update(consecutive_failures=0, last_success_at=at)
        elif outcome == "failed":
            values["consecutive_failures"] = sources.c.consecutive_failures + 1
        self._update_source(source_id, **values)

    # ---- reads ------------------------------------------------------------------------------------------------
    def get_source(self, source_id: str) -> SourceStatus | None:
        with self._engine.connect() as conn:
            rows = _rows(conn.execute(sa.select(sources).where(sources.c.id == source_id)))
        return source_status(rows[0]) if rows else None

    def _list_sources(self, where: Any = None) -> list[SourceStatus]:
        stmt = sa.select(sources).order_by(sources.c.id)
        if where is not None:
            stmt = stmt.where(where)
        with self._engine.connect() as conn:
            return [source_status(r) for r in _rows(conn.execute(stmt))]

    def list_sources(self) -> list[SourceStatus]:
        return self._list_sources()

    def sources_needing_reconcile(self) -> list[SourceStatus]:
        return self._list_sources(sa.or_(sources.c.active, sources.c.retrieval_state != "absent"))

    def pending_withdrawals(self) -> list[SourceStatus]:
        return self._list_sources(sources.c.retrieval_state == "withdrawal_pending")

    def _detail(self, conn: Connection, document_id: str) -> DocumentDetail:
        docs = _rows(conn.execute(sa.select(documents).where(documents.c.id == document_id)))
        if not docs:
            raise DocumentNotFound(document_id)
        src = _rows(conn.execute(sa.select(sources).where(sources.c.id == docs[0]["source_id"])))[0]
        decs = _rows(conn.execute(sa.select(decisions).where(decisions.c.document_id == document_id)))
        return document_detail(docs[0], src, decs)

    def get_document(self, document_id: str) -> DocumentDetail:
        try:
            uuid_text = str(uuid.UUID(document_id))
        except ValueError:
            raise DocumentNotFound(document_id) from None
        with self._engine.connect() as conn:
            return self._detail(conn, uuid_text)

    def list_documents(self, state, limit: int) -> list[DocumentSummary]:
        stmt = sa.select(documents.c.id, documents.c.source_id, documents.c.fetched_url, documents.c.body_sha256,
                         documents.c.content_sha256, documents.c.char_count, documents.c.fetched_at,
                         documents.c.final_url, documents.c.state, documents.c.gate_version, documents.c.findings,
                         documents.c.review_round, documents.c.open_findings)
        if state is not None:
            stmt = stmt.where(documents.c.state == state)
        stmt = stmt.order_by(documents.c.fetched_at.desc(), documents.c.id).limit(limit)
        with self._engine.connect() as conn:
            docs = _rows(conn.execute(stmt))
            if not docs:
                return []
            src_rows = {r["id"]: r for r in _rows(conn.execute(
                sa.select(sources).where(sources.c.id.in_({d["source_id"] for d in docs}))))}
            by_doc: dict[str, list[dict[str, Any]]] = {}
            for r in _rows(conn.execute(sa.select(decisions).where(
                    decisions.c.document_id.in_([d["id"] for d in docs])))):
                by_doc.setdefault(str(r["document_id"]), []).append(r)
        return [document_summary(d, src_rows[d["source_id"]], by_doc.get(str(d["id"]), [])) for d in docs]

    def counts(self) -> dict[str, int]:
        with self._engine.connect() as conn:
            total, active, pending = conn.execute(sa.select(
                sa.func.count(), sa.func.count().filter(sources.c.active),
                sa.func.count().filter(sources.c.retrieval_state == "withdrawal_pending"))).one()
            by_state = dict(conn.execute(sa.select(documents.c.state, sa.func.count()).group_by(documents.c.state)).all())
        return {"sources": total, "active_sources": active, "withdrawal_pending": pending,
                "ready_documents": by_state.get("ready", 0), "flagged_documents": by_state.get("flagged", 0),
                "rejected_documents": by_state.get("rejected", 0)}

    # ---- decision ---------------------------------------------------------------------------------------------
    def decide(self, document_id: str, decision: str, by: str, at: datetime,
               before_commit: Callable[[DocumentDetail, SourceStatus], str]) -> DocumentDetail:
        try:
            doc_uuid = str(uuid.UUID(document_id))
        except ValueError:
            raise DocumentNotFound(document_id) from None
        with self._engine.begin() as conn:
            try:
                doc, src = self._lock_doc_and_source(conn, doc_uuid)
            except KeyError:
                raise DocumentNotFound(document_id) from None
            decs = _rows(conn.execute(sa.select(decisions).where(decisions.c.document_id == doc_uuid)))
            check_decision_allowed(doc, src, decs)
            audit_id = before_commit(document_detail(doc, src, decs), source_status(src))
            conn.execute(decisions.insert().values(
                id=new_id(), document_id=doc_uuid, review_round=doc["review_round"], decision=decision,
                findings=list(doc["open_findings"]), decided_by=by, decided_at=at, audit_event_id=audit_id))
            new_state = "ready" if decision == "confirmed" else "rejected"
            conn.execute(documents.update().where(documents.c.id == doc_uuid).values(state=new_state))
            self._withdraw_if_current_and_not_ready(conn, doc, src, new_state)
            if self._fail_commit:
                raise RuntimeError("commit failed")
            # Read back inside the transaction: nothing after the commit may turn a committed decision into a failure.
            return self._detail(conn, doc_uuid)
