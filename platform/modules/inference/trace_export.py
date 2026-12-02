"""Export of meter rows to Langfuse (#20): metadata always, text only when the capture gate allowed it.

Delivery is tracked per row. A row is picked when it has no entry in `inference.trace_deliveries`, within the
look-back window; its id is recorded only after Langfuse answered and named no error for it. A row that
commits late, whatever its id, is therefore picked by the next run (no cursor, no lag). Events carry
deterministic ids, so a re-delivery is idempotent on the Langfuse side.

Every run also sends the dropped and lost row counters of this process's meter: rows the meter itself could
not keep are made visible in Langfuse instead of hidden. The counters are per process (the worker does not
see what the api dropped). Nothing here computes a deadline, a penalty or a score, and nothing here ever
fails a model call: errors are counted and logged by class name only.
"""
import json
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.pool import NullPool

from kernel.config import get_settings
from modules.inference.contract import ExportReport
from modules.inference.meter import TracePayload, calls, trace_deliveries, trace_payloads
from modules.inference.trace_transport import LangfuseTransport, TransportError

log = logging.getLogger("afi.inference.trace_export")

INGESTION_PATH = "/api/public/ingestion"
FAILURE_OUTCOMES = ("failed", "no_model", "interrupted")
_NS = uuid5(NAMESPACE_URL, "afi-platform/inference/langfuse")


def _id(*parts: object) -> str:
    return str(uuid5(_NS, ":".join(str(p) for p in parts)))


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _events(row, payload, process: str) -> list[dict]:
    """Two events per call: a trace and its generation. Metadata is numbers and enums only."""
    call_id, status = row.id, (payload.text_status if payload is not None else "not_applicable")
    exported = payload is not None and payload.text_status in ("exported", "output_withheld")
    trace_id = _id("trace", call_id)
    end = row.recorded_at
    start = end - timedelta(milliseconds=row.latency_ms)
    metadata = {"afi_trace_id": row.trace_id, "afi_call_id": call_id, "operation": row.operation,
                "priority": row.priority, "data_level": row.data_level, "provider": row.provider,
                "outcome": row.outcome, "attempt": row.attempt, "fallback_used": row.fallback_used,
                "error_kind": row.error_kind, "text_status": status, "latency_ms": row.latency_ms}
    text_in = payload.input_text if exported else None
    text_out = payload.output_text if exported else None
    failed = row.outcome in FAILURE_OUTCOMES
    generation = {
        "id": _id("generation", call_id), "traceId": trace_id, "name": row.task, "model": row.model,
        "startTime": _iso(start), "endTime": _iso(end), "metadata": metadata,
        "usageDetails": {"input": row.input_tokens, "output": row.output_tokens},
        "costDetails": {"total": float(row.cost_usd)},
        "level": "ERROR" if failed else "DEFAULT", "statusMessage": row.error_kind,
    }
    if text_in is not None:
        generation["input"] = text_in
    if text_out is not None:
        generation["output"] = text_out
    return [
        {"id": _id("event-trace", call_id), "type": "trace-create", "timestamp": _iso(end),
         "body": {"id": trace_id, "name": row.task, "timestamp": _iso(end),
                  "metadata": {"afi_trace_id": row.trace_id, "process": process}}},
        {"id": _id("event-generation", call_id), "type": "generation-create", "timestamp": _iso(end),
         "body": generation},
    ]


def _meter_event(now: datetime, process: str, dropped: int, lost: int) -> dict:
    trace_id = _id("meter", process, _iso(now))
    return {"id": _id("event-meter", process, _iso(now)), "type": "trace-create", "timestamp": _iso(now),
            "body": {"id": trace_id, "name": "afi.meter.status", "timestamp": _iso(now),
                     "metadata": {"process": process, "dropped_rows": dropped, "lost_rows": lost}}}


def _failed_event_ids(data: bytes) -> set[str] | None:
    """Ids Langfuse reported as errors in its 207 answer; None when the answer cannot be read."""
    try:
        errors = json.loads(data or b"{}").get("errors", [])
        return {str(e["id"]) for e in errors}
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def meter_counters() -> tuple[int, int]:
    from modules.inference.runtime import runtime
    try:
        stats = runtime().meter.stats()
        return int(stats["dropped"]), int(stats["lost"])
    except Exception:  # noqa: BLE001
        return 0, 0


def export_traces(*, now: datetime | None = None, transport: LangfuseTransport | None = None,
                  engine: sa.Engine | None = None, process: str = "worker") -> ExportReport:
    """Send the next batch of undelivered meter rows to Langfuse. Never raises."""
    settings = get_settings()
    trace = settings.trace
    if not trace.enabled:
        return ExportReport(exported=0, skipped=0, dropped_rows=0, lost_rows=0, statuses={})
    now = now or datetime.now(timezone.utc)
    dropped, lost = meter_counters()
    own_engine = engine is None
    try:
        if transport is None:
            transport = LangfuseTransport(trace.host or "", trace.public_key, trace.secret_key)  # type: ignore[arg-type]
        if engine is None:
            engine = sa.create_engine(settings.database_url, poolclass=NullPool,
                                      connect_args={"connect_timeout": 2, "options": "-c statement_timeout=5000"})
        return _run(engine, transport, trace, now, process, dropped, lost)
    except Exception as exc:  # noqa: BLE001 - an export failure is a counter, never an exception
        log.warning("trace export failed: kind=%s", type(exc).__name__)
        return ExportReport(exported=0, skipped=0, dropped_rows=dropped, lost_rows=lost, statuses={})
    finally:
        if own_engine and engine is not None:
            engine.dispose()


def _run(engine: sa.Engine, transport: LangfuseTransport, trace, now: datetime, process: str,
         dropped: int, lost: int) -> ExportReport:
    with engine.begin() as conn:  # purge: text never outlives its TTL, delivered or not
        conn.execute(sa.delete(trace_payloads).where(
            trace_payloads.c.created_at < now - timedelta(hours=trace.payload_ttl_hours)))
        rows = conn.execute(
            sa.select(calls, trace_payloads.c.input_text, trace_payloads.c.output_text, trace_payloads.c.text_status)
            .select_from(calls
                         .outerjoin(trace_deliveries, trace_deliveries.c.call_id == calls.c.id)
                         .outerjoin(trace_payloads, trace_payloads.c.call_id == calls.c.id))
            .where(trace_deliveries.c.call_id.is_(None),
                   calls.c.recorded_at >= now - timedelta(hours=trace.lookback_hours))
            .order_by(calls.c.id).limit(trace.batch_size)).all()
    events: list[dict] = []
    for r in rows:
        payload = None if r.text_status is None else TracePayload(
            input_text=r.input_text, output_text=r.output_text, text_status=r.text_status)
        events.extend(_events(r, payload, process))
    events.append(_meter_event(now, process, dropped, lost))
    body = json.dumps({"batch": events}, ensure_ascii=False).encode("utf-8")
    try:
        status, data = transport.post_json(INGESTION_PATH, body)
    except TransportError as exc:
        log.warning("trace export not delivered: kind=%s rows=%d", exc.kind, len(rows))
        return ExportReport(exported=0, skipped=len(rows), dropped_rows=dropped, lost_rows=lost, statuses={})
    failed = _failed_event_ids(data) if 200 <= status <= 299 else None
    if failed is None:
        log.warning("trace export not accepted: status=%s rows=%d", status, len(rows))
        return ExportReport(exported=0, skipped=len(rows), dropped_rows=dropped, lost_rows=lost, statuses={})
    done = [r for r in rows if not ({_id("event-trace", r.id), _id("event-generation", r.id)} & failed)]
    statuses: Counter[str] = Counter(r.text_status or "not_applicable" for r in done)
    if done:
        ids = [r.id for r in done]
        with engine.begin() as conn:
            conn.execute(pg_insert(trace_deliveries).values([{"call_id": i, "delivered_at": now} for i in ids])
                         .on_conflict_do_nothing())
            conn.execute(sa.delete(trace_payloads).where(trace_payloads.c.call_id.in_(ids)))
    return ExportReport(exported=len(done), skipped=len(rows) - len(done), dropped_rows=dropped, lost_rows=lost,
                        statuses=dict(statuses))
