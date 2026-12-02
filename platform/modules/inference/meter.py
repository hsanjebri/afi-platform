"""Meter: one row per model-call attempt (task, model, tokens, cost, latency), never a payload.

Recording never blocks and never raises: `AsyncMeter.record` only enqueues. A writer thread, waking on
an interval and not on enqueue, writes batches through a sink that talks only to our own database. A
full queue, a failing store or a slow store loses rows; they are counted, logged (class name and count
only) and shown in `stats()`. The table has no column that can hold a prompt, a reply, an option, a
payload or a key.
"""
import atexit
import logging
import queue
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Protocol

import sqlalchemy as sa
from pydantic import BaseModel, Field
from sqlalchemy import Engine, create_engine

from kernel.config import get_settings
from modules.inference.contract import DataLevel, Operation, Priority, Provider

SCHEMA = "inference"

log = logging.getLogger("afi.inference.meter")

Outcome = Literal["ok", "failed", "cached", "blocked", "no_model", "interrupted", "busy"]
FAILURE_OUTCOMES = frozenset({"failed", "no_model", "interrupted"})

_MILLION = Decimal(1_000_000)
_SIX_PLACES = Decimal("0.000001")


class TracePayload(BaseModel):
    """Redacted text that passed the trace gate (#20), or only the reason it did not. Never reaches `calls`."""

    input_text: str | None = Field(None, repr=False)
    output_text: str | None = Field(None, repr=False)
    text_status: str


class MeterRow(BaseModel):
    trace_id: str
    task: str
    operation: Operation
    priority: Priority
    data_level: DataLevel
    provider: Provider | None = None
    model: str | None = None
    outcome: Outcome
    error_kind: str | None = None
    attempt: int = Field(1, ge=0)
    input_tokens: int = Field(0, ge=0)
    output_tokens: int = Field(0, ge=0)
    cost_usd: float = Field(0.0, ge=0.0)
    latency_ms: int = Field(0, ge=0)
    fallback_used: bool = False
    trace_text: TracePayload | None = Field(None, repr=False)  # held by the sink in trace_payloads, not in calls


class MeterTotal(BaseModel):
    task: str
    model: str | None
    calls: int  # attempts that reached the provider or the policy; a `busy` refusal is not a call
    failures: int
    busy: int = 0  # attempts refused because the model was at its concurrency cap: no tokens, no cost
    input_tokens: int
    output_tokens: int
    cost_usd: float
    mean_latency_ms: float


def cost_usd(input_tokens: int, output_tokens: int, price_in_per_mtok: float, price_out_per_mtok: float) -> float:
    """Cost in USD computed by code: tokens times price per million tokens, rounded to 6 places."""
    total = (Decimal(input_tokens) * Decimal(str(price_in_per_mtok))
             + Decimal(output_tokens) * Decimal(str(price_out_per_mtok))) / _MILLION
    return float(total.quantize(_SIX_PLACES, rounding=ROUND_HALF_UP))


# Frozen copy of the `calls` table as created by inference_0002; later changes need a new revision.
metadata = sa.MetaData(schema=SCHEMA)
calls = sa.Table(
    "calls", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
    sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.Column("trace_id", sa.String(32), nullable=False),
    sa.Column("task", sa.String(100), nullable=False),
    sa.Column("operation", sa.String(16), nullable=False),
    sa.Column("priority", sa.String(16), nullable=False),
    sa.Column("data_level", sa.String(16), nullable=False),
    sa.Column("provider", sa.String(16)),
    sa.Column("model", sa.String(100)),
    sa.Column("outcome", sa.String(16), nullable=False),
    sa.Column("error_kind", sa.String(32)),
    sa.Column("attempt", sa.Integer, nullable=False),
    sa.Column("input_tokens", sa.Integer, nullable=False),
    sa.Column("output_tokens", sa.Integer, nullable=False),
    sa.Column("latency_ms", sa.Integer, nullable=False),
    sa.Column("cost_usd", sa.Numeric(14, 6), nullable=False),
    sa.Column("fallback_used", sa.Boolean, nullable=False),
    sa.Index("ix_inference_calls_task_model_recorded_at", "task", "model", "recorded_at"),
)

# Frozen copy of `trace_payloads` as created by inference_0004: the only place text may sit, for a short time.
trace_payloads = sa.Table(
    "trace_payloads", metadata,
    sa.Column("call_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.calls.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("input_text", sa.Text),
    sa.Column("output_text", sa.Text),
    sa.Column("text_status", sa.String(24), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
)
trace_deliveries = sa.Table(
    "trace_deliveries", metadata,
    sa.Column("call_id", sa.BigInteger, sa.ForeignKey(f"{SCHEMA}.calls.id", ondelete="CASCADE"), primary_key=True),
    sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
)


class MeterSink(Protocol):
    def write(self, rows: list[MeterRow]) -> None: ...

    def totals(self, since: datetime | None = None) -> list[MeterTotal]:
        """Totals per (task, model) over the rows recorded at or after `since` (all rows when None)."""
        ...


def totals_of(rows: list[MeterRow]) -> list[MeterTotal]:
    groups: dict[tuple[str, str | None], list[MeterRow]] = defaultdict(list)
    for row in rows:
        groups[(row.task, row.model)].append(row)
    out = []
    for (task, model), items in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        served = [r for r in items if r.outcome != "busy"]
        out.append(MeterTotal(
            task=task, model=model, calls=len(served),
            failures=sum(1 for r in items if r.outcome in FAILURE_OUTCOMES),
            busy=len(items) - len(served),
            input_tokens=sum(r.input_tokens for r in items),
            output_tokens=sum(r.output_tokens for r in items),
            cost_usd=round(sum(r.cost_usd for r in items), 6),
            mean_latency_ms=sum(r.latency_ms for r in served) / len(served) if served else 0.0,
        ))
    return out


class MemorySink:
    """Keeps rows in memory; for tests and for a deployment without a database."""

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self._rows: list[tuple[datetime, MeterRow]] = []
        self._lock = threading.Lock()

    @property
    def rows(self) -> list[MeterRow]:
        with self._lock:
            return [row for _, row in self._rows]

    def write(self, rows: list[MeterRow]) -> None:
        at = self._now()
        with self._lock:
            self._rows.extend((at, row) for row in rows)

    def totals(self, since: datetime | None = None) -> list[MeterTotal]:
        with self._lock:
            kept = [row for at, row in self._rows if since is None or at >= since]
        return totals_of(kept)


class SqlSink:
    """Writes to `inference.calls` through its own engine: short connect timeout, statement timeout."""

    def __init__(self, engine: Engine | None = None, *, statement_timeout_ms: int = 2000,
                 database_url: str | None = None) -> None:
        self.engine = engine or create_engine(
            database_url or get_settings().database_url,
            connect_args={"connect_timeout": 2, "options": f"-c statement_timeout={int(statement_timeout_ms)}"},
            pool_size=1, pool_timeout=2,
        )

    def write(self, rows: list[MeterRow]) -> None:
        if not rows:
            return
        with self.engine.begin() as conn:
            ids = conn.execute(
                sa.insert(calls).returning(calls.c.id, sort_by_parameter_order=True),
                [r.model_dump(exclude={"trace_text"}) for r in rows]).scalars().all()
            payloads = [{"call_id": i, **r.trace_text.model_dump()} for i, r in zip(ids, rows) if r.trace_text]
            if payloads:
                try:
                    with conn.begin_nested():  # a failed payload write never costs the meter rows
                        conn.execute(sa.insert(trace_payloads), payloads)
                except Exception as exc:  # noqa: BLE001
                    log.warning("trace payloads not written: kind=%s count=%d", type(exc).__name__, len(payloads))

    def totals(self, since: datetime | None = None) -> list[MeterTotal]:
        failed = sa.func.sum(sa.case((calls.c.outcome.in_(sorted(FAILURE_OUTCOMES)), 1), else_=0))
        busy = sa.func.sum(sa.case((calls.c.outcome == "busy", 1), else_=0))
        stmt = (
            sa.select(
                calls.c.task, calls.c.model, sa.func.count(), failed, busy,
                sa.func.sum(calls.c.input_tokens), sa.func.sum(calls.c.output_tokens),
                sa.func.sum(calls.c.cost_usd),
                sa.func.avg(sa.case((calls.c.outcome != "busy", calls.c.latency_ms))),
            )
            .group_by(calls.c.task, calls.c.model)
            .order_by(calls.c.task, calls.c.model)
        )
        if since is not None:
            stmt = stmt.where(calls.c.recorded_at >= since)
        with self.engine.connect() as conn:
            return [
                MeterTotal(task=t, model=m, calls=int(n) - int(b), failures=int(f), busy=int(b),
                           input_tokens=int(i), output_tokens=int(o), cost_usd=float(c),
                           mean_latency_ms=float(a) if a is not None else 0.0)
                for t, m, n, f, b, i, o, c, a in conn.execute(stmt)
            ]


class NullMeter:
    def record(self, row: MeterRow) -> None:
        return None

    def flush(self, timeout_s: float = 2.0) -> None:
        return None

    def close(self, timeout_s: float = 2.0) -> None:
        return None

    def stats(self) -> dict[str, int]:
        return {"queued": 0, "written": 0, "dropped": 0, "lost": 0}

    def totals(self, since: datetime | None = None) -> list[MeterTotal]:
        return []


class AsyncMeter:
    def __init__(self, sink: MeterSink, *, queue_max: int = 10_000, flush_interval_s: float = 1.0,
                 batch_max: int = 500) -> None:
        self._sink = sink
        self._queue: queue.Queue[MeterRow] = queue.Queue(maxsize=queue_max)
        self._interval = flush_interval_s
        self._batch_max = batch_max
        self._wake = threading.Event()  # set by flush and close only, never by record
        self._stop = threading.Event()
        self._idle = threading.Event()
        self._idle.set()
        self._start_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._written = 0
        self._dropped = 0
        self._lost = 0
        self._last_log: dict[str, float] = {}
        self._unlogged: dict[str, int] = {"dropped": 0, "lost": 0}
        self._count_lock = threading.Lock()
        self._atexit = False

    def record(self, row: MeterRow) -> None:
        """Enqueue a row. Never blocks, never raises."""
        try:
            self._queue.put_nowait(row)
        except Exception:
            self._count("dropped", 1, "RowDropped")
            return
        try:
            self._ensure_writer()
        except Exception:
            pass

    def _ensure_writer(self) -> None:
        if self._thread is not None or self._stop.is_set():
            return
        with self._start_lock:
            if self._thread is not None:
                return
            thread = threading.Thread(target=self._run, name="inference-meter-writer", daemon=True)
            thread.start()
            self._thread = thread
            if not self._atexit:
                atexit.register(self._at_exit)
                self._atexit = True

    def _count(self, counter: str, n: int, kind: str) -> None:
        with self._count_lock:
            if counter == "dropped":
                self._dropped += n
            else:
                self._lost += n
            self._unlogged[counter] += n
            now = time.monotonic()
            last = self._last_log.get(counter)
            if last is not None and now - last < 60.0:
                return
            self._last_log[counter] = now
            pending, self._unlogged[counter] = self._unlogged[counter], 0
        log.warning("meter rows %s: kind=%s count=%d", counter, kind, pending)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self._interval)
            self._wake.clear()
            self._drain()
        self._drain()

    def _drain(self) -> None:
        self._idle.clear()
        try:
            while True:
                batch: list[MeterRow] = []
                while len(batch) < self._batch_max:
                    try:
                        batch.append(self._queue.get_nowait())
                    except queue.Empty:
                        break
                if not batch:
                    return
                try:
                    self._sink.write(batch)
                    with self._count_lock:
                        self._written += len(batch)
                except Exception as exc:
                    self._count("lost", len(batch), type(exc).__name__)
        finally:
            self._idle.set()

    def flush(self, timeout_s: float = 2.0) -> None:
        """Ask the writer to drain now and wait up to `timeout_s` for it. Never raises."""
        deadline = time.monotonic() + timeout_s
        if self._thread is None:
            if self._queue.empty():
                return
            try:
                self._ensure_writer()
            except Exception:
                return
        while time.monotonic() < deadline:
            self._wake.set()
            if self._queue.empty() and self._idle.is_set():
                return
            time.sleep(0.01)

    def close(self, timeout_s: float = 2.0) -> None:
        """Flush, stop the writer thread and wait for it, all within `timeout_s`."""
        self.flush(timeout_s)
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout_s)
        if self._atexit:
            atexit.unregister(self._at_exit)
            self._atexit = False

    def _at_exit(self) -> None:
        self.close(2.0)

    def stats(self) -> dict[str, int]:
        with self._count_lock:
            return {"queued": self._queue.qsize(), "written": self._written,
                    "dropped": self._dropped, "lost": self._lost}

    def totals(self, since: datetime | None = None) -> list[MeterTotal]:
        return self._sink.totals(since)
