"""The call recorder: redacts in a worker thread, stores in AFI's own database, fails closed.

A `Capture` is what the service hands over after a successful, non-cached call: the raw request texts
and the reply as the adapter returned it, before `protection.restore`. The worker (never the calling
thread) redacts every string with all the call's known values, scans the redacted result, and stores it.
It drops the capture, counting the reason, on: a known value too short for guards to match, personal data
found after redaction, any other scan refusal, a refused redaction, a full queue, or any exception.
Nothing is ever raised to the caller, and no prompt, option or reply reaches a log, a repr or a counter.
"""
import queue
import threading
import time
from dataclasses import dataclass, field

from kernel.data_levels import DataLevel, highest_level
from kernel.telemetry import get_logger
from modules.guards.contract import GuardsError, OutboundScanRequest, value_matchable
from modules.inference.contract import Operation, Provider, RecordingStats
from modules.inference.protection import GuardsPort
from modules.inference.recording_store import RecordingStore, StoredRecording

log = get_logger("modules.inference.recording")

DROP_REASONS = ("known_value_too_short", "personal_data_found", "scan_failed", "redact_refused", "queue_full",
                "error")
_STOP = object()


@dataclass
class Capture:
    """One call's raw material. Text fields never appear in a repr."""

    trace_id: str
    task: str
    operation: Operation
    level: DataLevel
    messages: tuple[tuple[str, str, DataLevel | None], ...] = field(repr=False)
    options: tuple[str, ...] = field(default=(), repr=False)
    bidders: tuple[str, ...] = field(default=(), repr=False)
    persons: tuple[str, ...] = field(default=(), repr=False)
    references: tuple[str, ...] = field(default=(), repr=False)
    max_tokens: int = 1024
    temperature: float = 0.0
    reply: str = field(default="", repr=False)
    model: str = ""
    provider: Provider = "fake"
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    fallback_used: bool = False


class _Dropped(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DisabledRecorder:
    """Recording is off: nothing is queued, stored or counted."""

    def record(self, capture: Capture) -> None:
        return None

    def stats(self) -> RecordingStats:
        return RecordingStats()

    def flush(self, timeout_s: float = 2.0) -> bool:
        return True

    def close(self, timeout_s: float = 2.0) -> None:
        return None


class AsyncRecorder:
    def __init__(self, store: RecordingStore, guards: GuardsPort, *, queue_max: int = 10_000) -> None:
        self._store, self._guards = store, guards
        self._queue: queue.Queue = queue.Queue(maxsize=queue_max)
        self._lock = threading.Condition()
        self._thread: threading.Thread | None = None
        self._closed = False
        self._pending = 0
        self._queued = 0
        self._stored = 0
        self._reasons: dict[str, int] = {}

    # -- the caller's side: constant time, never raises

    def record(self, capture: Capture) -> None:
        try:
            with self._lock:
                if self._closed:
                    return
                self._start()
                self._queue.put_nowait(capture)
                self._pending += 1
                self._queued += 1
        except queue.Full:
            self._drop("queue_full")
        except Exception:  # noqa: BLE001 - recording can never fail a call
            self._drop("error")

    def _start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="inference-recorder", daemon=True)
            self._thread.start()

    # -- the worker

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            try:
                self._process(item)
                with self._lock:
                    self._stored += 1
            except _Dropped as exc:
                self._drop(exc.reason)
            except Exception:  # noqa: BLE001 - fail closed: drop, count, move on
                self._drop("error")
            finally:
                with self._lock:
                    self._pending -= 1
                    self._lock.notify_all()

    def _drop(self, reason: str) -> None:
        with self._lock:
            self._reasons[reason] = self._reasons.get(reason, 0) + 1
        log.warning("recording dropped reason=%s", reason)

    def _process(self, c: Capture) -> None:
        known = [*c.bidders, *c.persons, *c.references]
        if any(v and not value_matchable(v) for v in known):
            raise _Dropped("known_value_too_short")  # guards would skip it silently
        try:
            contents = [self._guards.redact(text, known).text for _, text, _ in c.messages]
            options = [self._guards.redact(text, known).text for text in c.options]
            reply = self._guards.redact(c.reply, known).text
        except GuardsError:
            raise _Dropped("redact_refused") from None
        levels: list[DataLevel | None] = [c.level]
        for text in (*contents, *options, reply):
            if not text:
                continue
            scan = self._guards.scan(OutboundScanRequest(
                text=text, task=c.task, model=c.model, clearance="confidential", level=c.level,
                known_bidders=list(c.bidders), known_names=list(c.persons),
                confidential_document_ids=list(c.references)))
            if not scan.allowed:
                raise _Dropped("personal_data_found" if "personal_data_found" in scan.reasons else "scan_failed")
            levels.append(scan.level)
        self._store.save(StoredRecording(
            trace_id=c.trace_id, task=c.task, operation=c.operation, level=highest_level(levels), model=c.model,
            request=[(role, content, level) for (role, _, level), content in zip(c.messages, contents)],
            options=options, max_tokens=c.max_tokens, temperature=c.temperature, reply=reply,
            provider=c.provider, input_tokens=c.input_tokens, output_tokens=c.output_tokens, cost_usd=c.cost_usd,
            latency_ms=c.latency_ms, fallback_used=c.fallback_used))

    # -- observation and shutdown

    def stats(self) -> RecordingStats:
        with self._lock:
            reasons = dict(self._reasons)
            return RecordingStats(queued=self._queued, stored=self._stored, dropped=sum(reasons.values()),
                                  reasons=reasons)

    def flush(self, timeout_s: float = 2.0) -> bool:
        """Wait until every accepted capture is stored or dropped; False when the time ran out."""
        end = time.monotonic() + timeout_s
        with self._lock:
            while self._pending > 0:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._lock.wait(left)
        return True

    def close(self, timeout_s: float = 2.0) -> None:
        """Drain the queue, then stop the worker. Never raises."""
        try:
            self.flush(timeout_s)
            with self._lock:
                self._closed = True
                thread = self._thread
            if thread is not None:
                try:
                    self._queue.put_nowait(_STOP)
                except queue.Full:
                    return
                thread.join(timeout_s)
        except Exception:  # noqa: BLE001
            pass
