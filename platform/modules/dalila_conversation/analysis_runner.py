"""The background analysis of typed turns (#43): a bounded in-process queue and one worker thread.

Only the redacted text and the keyed session reference are queued, never the raw text, never the conversation id,
and nothing goes to Redis, Celery or a log. A full queue drops the turn without waiting. Every failure is swallowed:
the reply of the turn is never changed and never delayed. The model calls run at priority `background`, which the
limiter of #23 keeps out of the places reserved for live replies.
"""
import logging
import queue
import threading
import time
from collections.abc import Callable

from modules.dalila_conversation import insight_events, turn_analysis
from modules.dalila_conversation.contract import TurnAnalysis
from modules.identity.contract import SessionRef

log = logging.getLogger("dalila_conversation")

QUEUE_MAX = 32      # team choice, `recommendation`: a turn that finds the queue full is not analysed

Analyse = Callable[[str], TurnAnalysis | None]
Publish = Callable[[TurnAnalysis, SessionRef], None]


class AnalysisRunner:
    def __init__(self, analyse: Analyse | None = None, publish: Publish | None = None,
                 queue_max: int = QUEUE_MAX) -> None:
        self._analyse = analyse or turn_analysis.analyse_turn
        self._publish = publish or insight_events.publish_analysis
        self._queue: queue.Queue[tuple[str, SessionRef] | None] = queue.Queue(maxsize=queue_max)
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None

    def submit(self, redacted_text: str, ref: SessionRef) -> bool:
        """Queue one turn; False when the queue is full. Never blocks, never raises."""
        try:
            self._queue.put_nowait((redacted_text, ref))
        except queue.Full:
            return False
        self._ensure_worker()
        return True

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name="dalila-turn-analysis", daemon=True)
                self._worker.start()

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                text, ref = item
                result = self._analyse(text)
                if result is not None:
                    self._publish(result, ref)
            except Exception as exc:  # noqa: BLE001  (a failed analysis is invisible to the visitor)
                log.warning("turn analysis failed: %s", type(exc).__name__)
            finally:
                self._queue.task_done()

    def pending(self) -> int:
        return self._queue.unfinished_tasks

    def wait_idle(self, timeout_s: float = 5.0) -> bool:
        """Tests: True once every queued turn was handled."""
        end = time.monotonic() + timeout_s
        while self._queue.unfinished_tasks and time.monotonic() < end:
            time.sleep(0.005)
        return self._queue.unfinished_tasks == 0

    def stop(self) -> None:
        worker = self._worker
        if worker is not None and worker.is_alive():
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                return
            worker.join(timeout=5)


_runner: AnalysisRunner | None = None
_runner_lock = threading.Lock()


def runner() -> AnalysisRunner:
    global _runner
    with _runner_lock:
        if _runner is None:
            _runner = AnalysisRunner()
        return _runner


def reset(new: AnalysisRunner | None = None) -> None:
    """Tests: stop the current runner and install `new` (None: a fresh one is made on the next turn)."""
    global _runner
    with _runner_lock:
        old, _runner = _runner, new
    if old is not None:
        old.stop()


def submit_turn_analysis(text: str | None, conversation_id: str) -> bool:
    """Queue a typed turn for analysis; False when skipped or dropped. Never raises, never waits.

    Skipped: a button turn, text under three letters, text that does not stay unchanged when redacted again, a
    conversation without a usable session reference (its signals could not be counted as sessions)."""
    try:
        if text is None or not turn_analysis.should_analyse(text, is_button=False):
            return False
        prepared = turn_analysis.prepare_text(text)
        if prepared is None:
            return False
        ref = insight_events.analysis_ref(conversation_id)
        if ref is None:
            return False
        return runner().submit(prepared, ref)
    except Exception as exc:  # noqa: BLE001
        log.warning("turn analysis not queued: %s", type(exc).__name__)
        return False
