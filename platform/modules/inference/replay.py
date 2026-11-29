"""Replay of recorded calls against a candidate registry, through the ordinary call path.

Every recording goes through `contract.generate`, `decide` or `stream` under a runtime whose registry is
the candidate: the gate, guards and locality checks of the live path apply, so a confidential recording
cannot reach an external model, and no adapter is ever called directly. The candidate runtime has the
cache off, recording off and a meter that never drops a row (`ListMeter`), so failed attempts that may have
been billed are counted as spend unknown instead of vanishing. A refused or failed replay is a row with a
code and no text.

`use_runtime` installs the candidate for the whole process: replay is for the CLI, not for a process that
is also serving live calls.
"""
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from modules.inference import contract
from modules.inference.comparison import compare, count_spend_unknown
from modules.inference.contract import (
    Comparison,
    DecideRequest,
    GenerateRequest,
    Recording,
    ReplayOutcome,
    ReplayReport,
)
from modules.inference.meter import MeterRow
from modules.inference.recording import DisabledRecorder
from modules.inference.reports import packaged_registry_sha256, read_reports, registry_sha256
from modules.inference.runtime import Runtime, build_runtime, runtime, use_runtime


@dataclass
class ListMeter:
    """A synchronous meter: `record` always appends, nothing is queued, bounded or dropped."""

    rows: list[MeterRow] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, row: MeterRow) -> None:
        with self._lock:
            self.rows.append(row)

    def flush(self, timeout_s: float = 2.0) -> None:
        return None

    def close(self, timeout_s: float = 2.0) -> None:
        return None

    def stats(self) -> dict[str, int]:
        return {"queued": 0, "written": len(self.rows), "dropped": 0, "lost": 0}

    def totals(self) -> list:
        return []

    def count(self) -> int:
        with self._lock:
            return len(self.rows)

    def since(self, start: int) -> list[MeterRow]:
        with self._lock:
            return list(self.rows[start:])


def candidate_runtime(base: Runtime, registry_path: Path, meter: ListMeter) -> Runtime:
    """The active runtime's adapters and guards with another registry: cache, recording and the real
    meter are off. The candidate shares the adapters, so closing it must not close them."""
    from kernel.config import get_settings

    inference = base.settings.model_copy(update={
        "registry_file": registry_path, "cache_enabled": False, "recording_enabled": False})
    candidate_settings = get_settings().model_copy(update={"inference": inference})
    return build_runtime(candidate_settings, adapters=base.adapters, meter=meter, guards=base.guards,
                         recorder=DisabledRecorder(), recording_store=base.recording_store,
                         clock=base.clock, sleep=base.sleep)


def _replay_one(recording: Recording) -> ReplayOutcome:
    messages = [{"role": m.role, "content": m.content, "level": m.level} for m in recording.request]
    try:
        if recording.operation == "decide":
            decision = contract.decide(DecideRequest(task=recording.task, messages=messages,
                                                     options=recording.options, options_level=recording.level))
            return ReplayOutcome(recording_id=recording.id, chosen=decision.choice, usage=decision.usage)
        request = GenerateRequest(task=recording.task, messages=messages, max_tokens=recording.max_tokens,
                                  temperature=recording.temperature)
        if recording.operation == "stream":
            parts: list[str] = []
            usage = None
            for chunk in contract.stream(request):
                parts.append(chunk.text)
                usage = chunk.usage or usage
            return ReplayOutcome(recording_id=recording.id, reply="".join(parts), usage=usage)
        result = contract.generate(request)
        return ReplayOutcome(recording_id=recording.id, reply=result.text, usage=result.usage)
    except Exception as exc:  # noqa: BLE001 - a refusal or failure is a row: its class name, never its message
        return ReplayOutcome(recording_id=recording.id, error_kind=type(exc).__name__)


def replay_recordings(recordings: list[Recording], registry_path: Path, base: Runtime | None = None
                      ) -> list[Comparison]:
    base = base or runtime()
    meter = ListMeter()
    candidate = candidate_runtime(base, registry_path, meter)
    rows: list[Comparison] = []
    try:
        with use_runtime(candidate):
            for recording in recordings:
                start = meter.count()
                outcome = _replay_one(recording)
                rows.append(compare(recording, outcome, count_spend_unknown(meter.since(start))))
    finally:
        for runner in (candidate.guard_runner, candidate.scan_runner):
            runner.close()  # the adapters, guards and store belong to the active runtime
    return rows


def build_report(recordings: list[Recording], registry_path: Path, base: Runtime | None = None) -> ReplayReport:
    rows = replay_recordings(recordings, registry_path, base)
    chain = read_reports()
    return ReplayReport(
        seq=max((r.seq for r in chain), default=0) + 1, recorded_at=datetime.now(UTC),
        registry_fingerprint=packaged_registry_sha256(), candidate_registry_sha256=registry_sha256(registry_path),
        recordings=len(rows), rows=rows)
