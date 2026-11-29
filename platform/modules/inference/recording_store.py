"""Storage of recorded model calls: one redacted row per successful, non-cached call.

The table is new (`inference.recordings`, revision `inference_0003`); `inference.calls` is untouched.
A row holds already-redacted text: the recorder redacts before calling `save`, and no writer here
reads, logs or rewrites a text. `save` never rewrites a text column and only raises the stored level
on a repeated `trace_id`.
"""
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy import Engine, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert

from kernel.config import get_settings
from kernel.data_levels import DATA_LEVELS, DataLevel
from modules.inference.contract import CallUsage, Message, Operation, Provider, Recording

SCHEMA = "inference"
MAX_LIMIT = 10_000
KEPT_DAYS = 30
_LEVEL_ARRAY = sa.cast(sa.literal(list(DATA_LEVELS), sa.ARRAY(sa.Text)), sa.ARRAY(sa.Text))


@dataclass
class StoredRecording:
    """What the recorder hands to a store: text is already redacted and never shown in a repr."""

    trace_id: str
    task: str
    operation: Operation
    level: DataLevel
    model: str
    request: list[tuple[str, str, DataLevel | None]] = field(repr=False)
    options: list[str] = field(default_factory=list, repr=False)
    max_tokens: int = 1024
    temperature: float = 0.0
    reply: str = field(default="", repr=False)
    provider: Provider = "fake"
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    fallback_used: bool = False
    recorded_at: datetime | None = None


class RecordingStore:
    """The two stores below; a protocol so the recorder never learns which one it holds."""

    def save(self, call: StoredRecording) -> None: ...

    def list(self, since: datetime | None = None, limit: int = 1000) -> list[Recording]: ...

    def purge(self, before: datetime) -> int: ...


def _now() -> datetime:
    return datetime.now(UTC)


def _raise_level(current: DataLevel, candidate: DataLevel) -> DataLevel:
    return candidate if DATA_LEVELS.index(candidate) > DATA_LEVELS.index(current) else current


# Frozen copy of the table as created by inference_0003; later changes need a new revision.
metadata = sa.MetaData(schema=SCHEMA)
recordings = sa.Table(
    "recordings", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
    sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.Column("trace_id", sa.String(32), nullable=False, unique=True),
    sa.Column("task", sa.String(100), nullable=False),
    sa.Column("operation", sa.String(16), nullable=False),
    sa.Column("level", sa.String(16), nullable=False),
    sa.Column("model", sa.String(100), nullable=False),
    sa.Column("request", JSONB, nullable=False),
    sa.Column("options", JSONB, nullable=False),
    sa.Column("max_tokens", sa.Integer, nullable=False),
    sa.Column("temperature", sa.Float, nullable=False),
    sa.Column("reply", sa.Text, nullable=False),
    sa.Column("provider", sa.String(16), nullable=False),
    sa.Column("input_tokens", sa.Integer, nullable=False),
    sa.Column("output_tokens", sa.Integer, nullable=False),
    sa.Column("cost_usd", sa.Numeric(14, 6), nullable=False),
    sa.Column("latency_ms", sa.Integer, nullable=False),
    sa.Column("fallback_used", sa.Boolean, nullable=False),
    sa.Index("ix_inference_recordings_task_model_recorded_at", "task", "model", "recorded_at"),
)


class SqlRecordingStore:
    """Rows in AFI's own PostgreSQL, through its own engine: short connect timeout, statement timeout."""

    def __init__(self, engine: Engine | None = None, *, statement_timeout_ms: int = 2000,
                 database_url: str | None = None) -> None:
        self.engine = engine or create_engine(
            database_url,
            connect_args={"connect_timeout": 2, "options": f"-c statement_timeout={int(statement_timeout_ms)}"},
            pool_size=1, pool_timeout=2,
        )

    def save(self, call: StoredRecording) -> None:
        values = {
            "trace_id": call.trace_id, "task": call.task, "operation": call.operation, "level": call.level,
            "model": call.model,
            "request": [{"role": role, "content": content, "level": level}
                        for role, content, level in call.request],
            "options": list(call.options), "max_tokens": call.max_tokens, "temperature": call.temperature,
            "reply": call.reply, "provider": call.provider, "input_tokens": call.input_tokens,
            "output_tokens": call.output_tokens, "cost_usd": call.cost_usd, "latency_ms": call.latency_ms,
            "fallback_used": call.fallback_used,
        }
        if call.recorded_at is not None:
            values["recorded_at"] = call.recorded_at
        # Only the level moves, and only upwards; the text columns are never rewritten.
        stmt = pg_insert(recordings).values([values]).on_conflict_do_update(
            index_elements=[recordings.c.trace_id],
            set_={"level": sa.case(
                (sa.func.array_position(_LEVEL_ARRAY, sa.text("EXCLUDED.level"))
                 > sa.func.array_position(_LEVEL_ARRAY, recordings.c.level),
                 sa.text("EXCLUDED.level")),
                else_=recordings.c.level)},
        )
        with self.engine.begin() as conn:
            conn.execute(stmt)

    def list(self, since: datetime | None = None, limit: int = 1000) -> list[Recording]:
        if not 1 <= limit <= MAX_LIMIT or (since is not None and since.tzinfo is None):
            raise ValueError("invalid query")
        stmt = sa.select(recordings).order_by(recordings.c.id.desc()).limit(limit)
        if since is not None:
            stmt = stmt.where(recordings.c.recorded_at >= since)
        with self.engine.connect() as conn:
            return [_from_row(row) for row in conn.execute(stmt).mappings()]

    def purge(self, before: datetime) -> int:
        if before.tzinfo is None:
            raise ValueError("invalid purge boundary")
        with self.engine.begin() as conn:
            result = conn.execute(sa.delete(recordings).where(recordings.c.recorded_at <= before))
            return int(result.rowcount or 0)


class MemoryRecordingStore:
    """The same rules in memory, for tests and for a deployment without a database."""

    def __init__(self, clock: Callable[[], datetime] = _now) -> None:
        self._clock = clock
        self._rows: list[tuple[int, StoredRecording]] = []
        self._by_trace: dict[str, tuple[int, StoredRecording]] = {}
        self._next_id = 1
        self._lock = threading.Lock()

    def save(self, call: StoredRecording) -> None:
        with self._lock:
            known = self._by_trace.get(call.trace_id)
            if known is not None:
                known[1].level = _raise_level(known[1].level, call.level)
                return
            call.recorded_at = call.recorded_at or self._clock()
            entry = (self._next_id, call)
            self._next_id += 1
            self._rows.append(entry)
            self._by_trace[call.trace_id] = entry

    def list(self, since: datetime | None = None, limit: int = 1000) -> list[Recording]:
        if not 1 <= limit <= MAX_LIMIT or (since is not None and since.tzinfo is None):
            raise ValueError("invalid query")
        with self._lock:
            rows = list(reversed(self._rows))
        if since is not None:
            rows = [r for r in rows if r[1].recorded_at is not None and r[1].recorded_at >= since]
        return [_recording(call, seq) for seq, call in rows[:limit]]

    def purge(self, before: datetime) -> int:
        if before.tzinfo is None:
            raise ValueError("invalid purge boundary")
        with self._lock:
            kept = []
            removed = 0
            for entry in self._rows:
                call = entry[1]
                if call.recorded_at is not None and call.recorded_at <= before:
                    removed += 1
                    self._by_trace.pop(call.trace_id, None)
                else:
                    kept.append(entry)
            self._rows = kept
        return removed


def _recording(call: StoredRecording, seq: int) -> Recording:
    request = [Message(role=role, content=content, level=level) for role, content, level in call.request]
    usage = CallUsage(provider=call.provider, model=call.model, input_tokens=call.input_tokens,
                      output_tokens=call.output_tokens, cost_usd=call.cost_usd, latency_ms=call.latency_ms,
                      fallback_used=call.fallback_used, trace_id=call.trace_id)
    return Recording(
        id=seq, seq=seq, recorded_at=call.recorded_at or _now(), trace_id=call.trace_id, task=call.task,
        operation=call.operation, level=call.level, model=call.model, request=request, options=list(call.options),
        max_tokens=call.max_tokens, temperature=call.temperature, reply=call.reply, usage=usage)


def _from_row(row) -> Recording:
    request = [Message(role=m["role"], content=m["content"], level=m.get("level")) for m in row["request"]]
    usage = CallUsage(provider=row["provider"], model=row["model"], input_tokens=row["input_tokens"],
                      output_tokens=row["output_tokens"], cost_usd=float(row["cost_usd"]),
                      latency_ms=row["latency_ms"], fallback_used=row["fallback_used"],
                      trace_id=row["trace_id"])
    return Recording(
        id=row["id"], seq=row["id"], recorded_at=row["recorded_at"], trace_id=row["trace_id"],
        task=row["task"], operation=row["operation"], level=row["level"], model=row["model"], request=request,
        options=list(row["options"]), max_tokens=row["max_tokens"], temperature=row["temperature"],
        reply=row["reply"], usage=usage)


def retention_cutoff(now: datetime, days: int = KEPT_DAYS) -> datetime:
    """The instant rows stop being kept: exactly `days` old is at the boundary and is purged."""
    return now - timedelta(days=days)


_store: RecordingStore | None = None
_store_lock = threading.Lock()


def store() -> RecordingStore:
    """The recording store of this process: built once from the inference settings."""
    global _store
    with _store_lock:
        if _store is None:
            settings = get_settings()
            inf = settings.inference
            if inf.recording_store == "sql":
                _store = SqlRecordingStore(statement_timeout_ms=inf.recording_statement_timeout_ms,
                                           database_url=settings.database_url)
            else:
                _store = MemoryRecordingStore()
        return _store


def use_store(replacement: RecordingStore) -> None:
    """Substitute the store (tests and a deployment without a database)."""
    global _store
    with _store_lock:
        _store = replacement


def reset_store() -> None:
    """Forget the built store so the next `store()` builds a fresh one (tests)."""
    global _store
    with _store_lock:
        _store = None
