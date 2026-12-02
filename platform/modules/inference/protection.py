"""Protection of calls that leave AFI: the port to guards, a bounded runner and the per-call pipeline.

A call whose eligible chain holds a destination that is not local goes through a pure pre-flight
(redaction and a screen of the strings that would be sent), then, per non-local model, through
transform (optional pseudonymisation), build, scan of what is sent, an egress record written before
the send, and restoration of that attempt's reply. A local destination is never scanned or recorded.

Decision order for a call whose chain holds a non-local model; the first step that decides fixes the
reason: (1) level gate, `PolicyBlocked`; (2) outbound scan of what would be sent, a finding on every
external destination is `PolicyBlocked`; a store failure, on this call or an earlier one, cannot
prevent or replace this step; (3) egress record, when it cannot be written nothing is sent and the
call is unavailable; (4) provider, not configured, refused or failed is unavailable; (5) deadline,
a timeout only when the budget runs out before inference has decided.

Two lanes, one `GuardRunner` each, with separate pools and breakers: store-free calls (redact, scan)
and store-backed calls (pseudonymise, restore, digest, record). A store failure therefore never
prevents the scan of a later call; both lanes fail closed. For a task that pseudonymises, the text to
scan does not exist until the pseudonym store answers: a store failure there is unavailable, even if
the text would also have had a finding.

Rules kept here: the scan runs on the exact strings handed to the adapter, each alone and joined; a
failure code (anything but a finding) is a failure, never a level; guards is reached only through
`modules.guards.contract`, only through a `GuardRunner` per lane (fixed daemon workers, no queue, a breaker that
fails closed, every wait bounded by the time left to the call); nothing here logs or raises with a
prompt, an option, a reply, an original value or a key. Errors carry only a kind.
"""
import hashlib
import json
import logging
import queue
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol, TypeVar

from kernel.data_levels import DATA_LEVELS, DataLevel, ModelClearance, highest_level
from kernel.telemetry import capture, restored
from modules.guards.contract import (
    EgressRecord,
    GuardsError,
    GuardsUnavailable,
    OutboundScan,
    OutboundScanRequest,
    PseudonymiseRequest,
    PseudonymisedText,
    RedactionResult,
    payload_digest,
    pseudonymise,
    record_egress,
    redact_personal_data,
    restore,
    scan_outbound,
)
from modules.inference.adapters.base import Budget, ProviderError
from modules.inference.cache import cacheable
from modules.inference.contract import ReadImageRequest, SpeakRequest, TaskSpec, TranscribeRequest
from modules.inference.locality import effective_clearance
from modules.inference.registry import ModelEntry

log = logging.getLogger("afi.inference.protection")

T = TypeVar("T")

GUARDS_WAIT_FRACTION = 0.5
FINDING_REASONS = frozenset({"level_above_clearance", "personal_data_found"})
SCREEN_CLEARANCE: ModelClearance = "internal"  # what every external model is capped at


# -- the port ------------------------------------------------------------------------------------


class GuardsPort(Protocol):
    def redact(self, text: str, known_names: list[str]) -> RedactionResult: ...

    def scan(self, request: OutboundScanRequest) -> OutboundScan: ...

    def pseudonymise(self, request: PseudonymiseRequest) -> PseudonymisedText: ...

    def restore(self, text: str, issued: PseudonymisedText) -> str: ...

    def digest(self, payload: str) -> str: ...

    def record(self, record: EgressRecord) -> EgressRecord: ...


class ContractGuards:
    """The production port: each method delegates to `modules.guards.contract`."""

    def redact(self, text: str, known_names: list[str]) -> RedactionResult:
        return redact_personal_data(text, known_names)

    def scan(self, request: OutboundScanRequest) -> OutboundScan:
        return scan_outbound(request)

    def pseudonymise(self, request: PseudonymiseRequest) -> PseudonymisedText:
        return pseudonymise(request)

    def restore(self, text: str, issued: PseudonymisedText) -> str:
        return restore(text, issued)

    def digest(self, payload: str) -> str:
        return payload_digest(payload)

    def record(self, record: EgressRecord) -> EgressRecord:
        return record_egress(record)


# -- the runner ----------------------------------------------------------------------------------


def _in_carrier(fn: Callable[[], T], carrier: dict[str, str]) -> Callable[[], T]:
    """Run `fn` under the caller's request id and trace ids only; no other context variable is carried."""

    def run() -> T:
        with restored(carrier):
            return fn()

    return run


class _Job:
    __slots__ = ("fn", "done", "value", "kind")

    def __init__(self, fn: Callable[[], Any]) -> None:
        self.fn = fn
        self.done = threading.Event()
        self.value: Any = None
        self.kind: str | None = None  # None = ok, else the ProviderError kind to raise


class GuardRunner:
    """A fixed pool of daemon workers for every guards call made by inference.

    No queue: when no worker is free the call fails at once. A caller waits at most
    `min(timeout_s, attempt time left, GUARDS_WAIT_FRACTION x call time left)`; on a timeout it stops
    waiting (the abandoned job ends on its worker, so threads never exceed `workers`) and a breaker
    opens for `breaker_s`: while open nothing is run and every call fails with `guard_unavailable`,
    so nothing is sent externally. A refusal never opens the breaker. Errors carry only a kind.
    """

    def __init__(self, workers: int, timeout_s: float, breaker_s: float,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if workers < 1:
            raise ValueError("workers must be at least 1")
        self._timeout_s, self._breaker_s, self._clock = timeout_s, breaker_s, clock
        self._lock = threading.Lock()
        self._jobs: queue.SimpleQueue[_Job | None] = queue.SimpleQueue()
        self._workers = workers
        self._idle = workers
        self._open_until = 0.0
        self._closed = False
        self._counts = {"completed": 0, "timeouts": 0, "busy": 0, "breaker_rejected": 0, "refused": 0}
        self._threads = [threading.Thread(target=self._work, name=f"inference-guards-{i}", daemon=True)
                         for i in range(workers)]
        for thread in self._threads:
            thread.start()

    def _work(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                return
            try:
                job.value = job.fn()
            except GuardsUnavailable:
                job.kind = "guard_unavailable"
            except BaseException:  # noqa: BLE001 - any other failure is a refusal; its text is dropped
                job.kind = "guard_refused"
            finally:
                job.fn = None  # type: ignore[assignment]
                with self._lock:
                    self._idle += 1
                    self._counts["completed"] += 1
                job.done.set()

    def breaker_open(self) -> bool:
        return self._clock() < self._open_until

    def limit(self, call_deadline: float, attempt_deadline: float | None = None) -> float:
        """The longest a caller waits: min(timeout, attempt time left, half of the call's time left)."""
        now = self._clock()
        limit = min(self._timeout_s, GUARDS_WAIT_FRACTION * (call_deadline - now))
        if attempt_deadline is not None:
            limit = min(limit, attempt_deadline - now)
        return limit

    def _open_breaker(self) -> None:
        self._open_until = self._clock() + self._breaker_s

    def run(self, fn: Callable[[], T], *, call_deadline: float, attempt_deadline: float | None = None) -> T:
        failed, value = self._submit_and_wait(fn, call_deadline, attempt_deadline)
        if failed is not None:
            raise ProviderError(failed) from None  # raised outside any handler: no context, no cause
        return value

    def _submit_and_wait(self, fn: Callable[[], T], call_deadline: float,
                         attempt_deadline: float | None) -> tuple[Any, Any]:
        if self.breaker_open():
            self._bump("breaker_rejected")
            return "guard_unavailable", None
        limit = self.limit(call_deadline, attempt_deadline)
        if limit <= 0:
            return "guard_unavailable", None
        job = _Job(_in_carrier(fn, capture()))
        with self._lock:
            if self._closed or self._idle == 0:
                self._counts["busy"] += 1
                return "guard_unavailable", None
            self._idle -= 1
        self._jobs.put(job)
        if not job.done.wait(limit):
            self._bump("timeouts")
            self._open_breaker()
            return "guard_unavailable", None
        if job.kind is not None:
            if job.kind == "guard_unavailable":
                self._open_breaker()
            else:
                self._bump("refused")
            return job.kind, None
        return None, job.value

    def _bump(self, name: str) -> None:
        with self._lock:
            self._counts[name] += 1

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {"workers": self._workers, "idle": self._idle, "breaker_open": self.breaker_open(),
                    **self._counts}

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        for _ in self._threads:
            self._jobs.put(None)


# -- pure helpers --------------------------------------------------------------------------------


def is_local_destination(rt: Any, entry: ModelEntry) -> bool:
    """True when the entry's destination is local: nothing leaves AFI, so guards is skipped."""
    return effective_clearance("confidential", entry.provider, rt.base_urls.get(entry.provider),
                               rt.settings.local_host_names) == "confidential"


def scan_set(wire: Sequence[str], option_lines: Sequence[str], sources: Sequence[str],
             sent_options: Sequence[str] | None = None) -> tuple[str, ...]:
    """Every string to scan for one request: each wire string, option line and caller source alone, then
    the wire strings joined with a space and joined with nothing, then (decide) the options as sent, with no
    label, joined with a space and joined with nothing; deduplicated, in that order."""
    parts = [*wire, *option_lines, *sources, " ".join(wire), "".join(wire)]
    if sent_options:
        parts += [" ".join(sent_options), "".join(sent_options)]
    return tuple(dict.fromkeys(parts))


def has_failure_code(scan: OutboundScan) -> bool:
    """True when the result carries a reason that is not a finding (a failure, never a level)."""
    return any(reason not in FINDING_REASONS for reason in scan.reasons)


def declared_level(gate_level: DataLevel, pseudonymising: bool) -> DataLevel:
    """The level declared to the scan: a pseudonymised text is at least internal, never lower."""
    return highest_level([gate_level, "internal"]) if pseudonymising else gate_level


def request_sources(request: Any) -> tuple[str, ...]:
    """The caller-derived strings in order: message contents, then decide options, or the embed texts.
    Audio has none (it is never scanned); a speak request has its text."""
    if isinstance(request, (TranscribeRequest, ReadImageRequest)):
        return ()
    if isinstance(request, SpeakRequest):
        return (request.text,)
    texts = getattr(request, "texts", None)
    if texts is not None:
        return tuple(texts)
    out = [m.content for m in request.messages]
    out.extend(getattr(request, "options", None) or [])
    return tuple(out)


@dataclass(frozen=True)
class Built:
    """What a builder returns for one model: the object handed to the adapter and its strings.

    `outbound` is the list of `ChatMessage` (built with `model_construct`) or the list of embed texts.
    `wire` holds the very string objects of `outbound`, in wire order. `option_lines` are the rendered
    decide option lines (`[A] ...`); `sent_options` the options as sent (decide only).
    """

    outbound: Any = field(repr=False)
    wire: tuple[str, ...] = field(repr=False)
    option_lines: tuple[str, ...] = field(default=(), repr=False)
    sent_options: tuple[str, ...] | None = field(default=None, repr=False)


Builder = Callable[[ModelEntry, tuple[str, ...]], Built]


@dataclass(frozen=True)
class Preflight:
    failed_kind: str | None = None  # "guard_unavailable" | "guard_refused" when step 0 failed
    screen_level: DataLevel = "confidential"
    redacted: tuple[str, ...] = field(default=(), repr=False)
    removed: int = 0  # items redaction replaced


@dataclass(frozen=True)
class Prepared:
    outbound: Any = field(repr=False)
    wire: tuple[str, ...] = field(repr=False)
    scanned: tuple[str, ...] = field(repr=False)
    level: DataLevel
    findings: tuple[str, ...]
    replaced: int
    mapping_id: str | None
    issued: tuple[PseudonymisedText, ...] = field(repr=False)
    sent_options: tuple[str, ...] | None = field(repr=False)


@dataclass(frozen=True)
class _Transformed:
    texts: tuple[str, ...] = field(repr=False)
    issued: tuple[PseudonymisedText, ...] = field(repr=False)
    replaced: int
    mapping_id: str | None


@dataclass(frozen=True)
class _Outcome:
    level: DataLevel
    findings: tuple[str, ...]
    failure: bool
    refused: bool


def _summarise(results: Sequence[OutboundScan]) -> _Outcome:
    kinds = sorted({f.kind for r in results for f in r.findings})
    return _Outcome(
        level=highest_level(r.level for r in results) if results else "confidential",
        findings=tuple(kinds),
        failure=any(has_failure_code(r) for r in results),
        refused=any(not r.allowed for r in results),
    )


# -- the per-call pipeline -----------------------------------------------------------------------


class CallProtection:
    """The protection of one call: pre-flight, then per non-local model prepare, record_send, restore.

    Used by one call at a time. Does nothing for a local destination.
    """

    def __init__(self, rt: Any, spec: TaskSpec, request: Any, operation: str, gate_level: DataLevel,
                 trace: str, call_deadline: float) -> None:
        self._rt, self._spec, self._request = rt, spec, request
        self._operation, self._gate_level, self._trace = operation, gate_level, trace
        self._call_deadline = call_deadline
        self._known = getattr(request, "known", None)
        self._sources = request_sources(request)
        self._guards: GuardsPort = rt.guards
        self._runner: GuardRunner = rt.guard_runner
        self._scan_runner: GuardRunner = rt.scan_runner
        self._preflight: Preflight | None = None
        self._transformed: _Transformed | None = None
        self._prepared: dict[str, Prepared] = {}
        self._refused_ids: set[str] = set()
        self._refused_levels: list[DataLevel] = []
        self._refused_clearances: list[ModelClearance] = []
        self.in_chain_failed = False
        # what each model was sent (None = local, unredacted) and answered; read only by the trace capture
        self.sent: dict[str, Prepared | None] = {}
        self.replies: dict[str, str] = {}

    # -- helpers

    def known_for_trace(self) -> tuple[list[str], list[str]]:
        """(known values other than persons, known persons) of the request, for the trace gate."""
        bidders, persons, references = self._lists()
        return [*bidders, *references], persons

    def is_local_entry(self, entry: ModelEntry) -> bool:
        return self._is_local(entry)

    def _lists(self) -> tuple[list[str], list[str], list[str]]:
        k = self._known
        if k is None:
            return [], [], []
        return list(k.bidders), list(k.persons), list(k.references)

    def _scan_request(self, text: str, model_id: str, clearance: ModelClearance, level: DataLevel
                      ) -> OutboundScanRequest:
        bidders, persons, references = self._lists()
        return OutboundScanRequest(text=text, task=self._spec.task, model=model_id, clearance=clearance,
                                   level=level, known_bidders=bidders, known_names=persons,
                                   confidential_document_ids=references)

    def _is_local(self, entry: ModelEntry) -> bool:
        return is_local_destination(self._rt, entry)

    def _clearance(self, entry: ModelEntry) -> ModelClearance:
        return effective_clearance(entry.clearance, entry.provider, self._rt.base_urls.get(entry.provider),
                                   self._rt.settings.local_host_names)

    def _run(self, fn: Callable[[], T], attempt_deadline: float | None = None,
             runner: GuardRunner | None = None) -> T:
        return (runner or self._runner).run(fn, call_deadline=self._call_deadline, attempt_deadline=attempt_deadline)

    # -- step 0

    def preflight(self, eligible: Sequence[ModelEntry], build: Builder) -> Preflight | None:
        """Redact every source and screen what would be sent from the untransformed request. Pure, no
        I/O beyond guards' own. None when every eligible model is local. Never raises."""
        external = [m for m in eligible if not self._is_local(m)]
        if not external:
            return None
        try:
            result = self._preflight_checked(external, build)
        except ProviderError as exc:
            result = Preflight(failed_kind=exc.kind)
        except Exception:  # noqa: BLE001 - nothing escapes the pre-flight; it fails closed
            result = Preflight(failed_kind="guard_refused")
        if result.failed_kind:
            log.warning("guards pre-flight failed kind=%s external_models=%d", result.failed_kind, len(external))
        self._preflight = result
        return result

    def _preflight_checked(self, external: list[ModelEntry], build: Builder) -> Preflight:
        screens: dict[tuple, tuple[str, Built]] = {}
        for entry in external:
            built = build(entry, self._sources)
            screens.setdefault((built.wire, built.option_lines), (entry.id, built))
        known_names = [] if self._spec.pseudonymise else self._lists()[1]
        sources = self._sources
        gate_level = self._gate_level

        def work() -> tuple[tuple[str, ...], int, _Outcome]:
            redactions = [self._guards.redact(text, known_names) for text in sources]
            removed = sum(sum(r.removed.values()) for r in redactions)
            results: list[OutboundScan] = []
            for model_id, built in screens.values():
                for text in scan_set(built.wire, built.option_lines, sources, built.sent_options):
                    results.append(self._guards.scan(
                        self._scan_request(text, model_id, SCREEN_CLEARANCE, gate_level)))
            return tuple(r.text for r in redactions), removed, _summarise(results)

        redacted, removed, outcome = self._run(work, runner=self._scan_runner)
        if outcome.failure:
            return Preflight(failed_kind="guard_refused")
        return Preflight(screen_level=outcome.level, redacted=redacted, removed=removed)

    def eligible_after(self, preflight: Preflight | None, eligible: Sequence[ModelEntry]) -> list[ModelEntry]:
        """The chain without its non-local models when the pre-flight failed."""
        if preflight is None or not preflight.failed_kind:
            return list(eligible)
        return [m for m in eligible if self._is_local(m)]

    def cache_allowed(self, preflight: Preflight | None, operation: str, temperature: float | None) -> bool:
        """The cache rule. All local: the gate level decides. Otherwise the pre-flight must have
        succeeded and the screen level must be cacheable, with no pseudonymisation, no known values and
        nothing replaced by redaction."""
        if preflight is None:
            return cacheable(operation, self._gate_level, temperature=temperature)
        if preflight.failed_kind:
            return False
        if self._spec.pseudonymise or (self._known is not None and not self._known.is_empty()):
            return False
        if preflight.removed:
            return False
        return cacheable(operation, preflight.screen_level, temperature=temperature)

    def cache_write_allowed(self) -> bool:
        """False once a failure code was met inside the chain."""
        return not self.in_chain_failed

    # -- steps 1 to 3

    def _transform(self, attempt_deadline: float | None) -> _Transformed:
        if self._transformed is not None:
            return self._transformed
        pf = self._preflight
        if pf is None or pf.failed_kind:
            raise ProviderError("guard_refused")
        if not self._spec.pseudonymise:
            self._transformed = _Transformed(texts=pf.redacted, issued=(), replaced=pf.removed, mapping_id=None)
            return self._transformed
        bidders, persons, references = self._lists()
        scope = (self._known.scope if self._known is not None and self._known.scope else None) or self._trace
        redacted = pf.redacted

        def work() -> tuple[PseudonymisedText, ...]:
            return tuple(self._guards.pseudonymise(PseudonymiseRequest(
                text=text, scope=scope, known_bidders=bidders, known_persons=persons,
                known_references=references)) for text in redacted)

        issued = self._run(work, attempt_deadline)
        mapping_ids = {i.mapping_id for i in issued}
        if len(mapping_ids) > 1:
            raise ProviderError("guard_refused")
        replaced = pf.removed + sum(len(i.pseudonyms) for i in issued)
        self._transformed = _Transformed(
            texts=tuple(i.text for i in issued), issued=issued, replaced=replaced,
            mapping_id=next(iter(mapping_ids)) if mapping_ids else None)
        return self._transformed

    def prepare(self, entry: ModelEntry, budget: Budget, build: Builder) -> Prepared:
        """Transform (once), build and scan what is sent, for one non-local model; memoised by model id.

        Raises ProviderError: `scan_refused` (a finding: this destination is removed),
        `guard_refused` (a failure code, a refusal, or a mismatch), `guard_unavailable`, or
        `guard_skipped` once a failure code was met for the call."""
        if self._is_local(entry):
            raise ProviderError("guard_refused")  # a local destination never goes through here
        if self.in_chain_failed:
            raise ProviderError("guard_skipped")
        if entry.id in self._refused_ids:
            raise ProviderError("scan_refused")
        known = self._prepared.get(entry.id)
        if known is not None:
            return known
        transformed = self._transform(budget.deadline)
        built = build(entry, transformed.texts)
        wire = tuple(built.wire)
        scanned = scan_set(wire, built.option_lines, transformed.texts, built.sent_options)
        declared = declared_level(self._gate_level, self._spec.pseudonymise)
        clearance = self._clearance(entry)
        model_id = entry.id

        def work() -> _Outcome:
            results: list[OutboundScan] = []
            for text in scanned:
                result = self._guards.scan(self._scan_request(text, model_id, clearance, declared))
                results.append(result)
                if has_failure_code(result):
                    break
            return _summarise(results)

        outcome = self._run(work, budget.deadline, runner=self._scan_runner)
        if outcome.failure:
            self.in_chain_failed = True
            log.warning("guards scan failure code model=%s", model_id)
            raise ProviderError("guard_refused")
        if outcome.refused:
            self._refused_ids.add(model_id)
            self._refused_levels.append(outcome.level)
            self._refused_clearances.append(clearance)
            log.info("guards scan refused model=%s level=%s", model_id, outcome.level)
            raise ProviderError("scan_refused")
        prepared = Prepared(outbound=built.outbound, wire=wire, scanned=scanned, level=outcome.level,
                            findings=outcome.findings, replaced=transformed.replaced,
                            mapping_id=transformed.mapping_id, issued=transformed.issued,
                            sent_options=built.sent_options)
        self._prepared[model_id] = prepared
        return prepared

    # -- step 4

    def record_send(self, entry: ModelEntry, prepared: Prepared, budget: Budget) -> None:
        """Write the egress record for one send, before it. Returns only when the record was written;
        any failure raises `guard_unavailable` or `guard_refused` and nothing may be sent."""
        canonical = json.dumps(
            [[m.role, m.content] if hasattr(m, "content") else m for m in prepared.outbound],
            ensure_ascii=False, separators=(",", ":"))
        spec, level, findings = self._spec, prepared.level, list(prepared.findings)

        def work() -> None:
            digest = self._guards.digest(canonical)
            self._guards.record(EgressRecord(
                at=datetime.now(timezone.utc), task=spec.task, provider=entry.provider, model=entry.id,
                level=level, mapping_id=prepared.mapping_id, findings=findings, blocked=False,
                replaced=prepared.replaced, payload_digest=digest))

        self._run(work, budget.deadline)

    def record_audio_send(self, entry: ModelEntry, request: TranscribeRequest, budget: Budget) -> None:
        """Write the egress record for one audio send, before it: a digest and sizes only, never the audio.
        Returns only when the record was written; any failure raises and nothing may be sent."""
        canonical = json.dumps({"kind": "audio", "mime_type": request.mime_type, "bytes": len(request.audio),
                                "sha256": hashlib.sha256(request.audio).hexdigest()}, sort_keys=True)
        spec, level = self._spec, self._gate_level

        def work() -> None:
            digest = self._guards.digest(canonical)
            self._guards.record(EgressRecord(
                at=datetime.now(timezone.utc), task=spec.task, provider=entry.provider, model=entry.id,
                level=level, mapping_id=None, findings=[], blocked=False, replaced=0, payload_digest=digest))

        self._run(work, budget.deadline)

    def record_image_send(self, entry: ModelEntry, request: ReadImageRequest, budget: Budget) -> None:
        """Write the egress record for one image send, before it: a digest and sizes only, never the image.
        Returns only when the record was written; any failure raises and nothing may be sent."""
        canonical = json.dumps({"kind": "image", "mime_type": request.mime_type, "bytes": len(request.image),
                                "sha256": request.image_sha256()}, sort_keys=True)
        spec, level = self._spec, self._gate_level

        def work() -> None:
            digest = self._guards.digest(canonical)
            self._guards.record(EgressRecord(
                at=datetime.now(timezone.utc), task=spec.task, provider=entry.provider, model=entry.id,
                level=level, mapping_id=None, findings=[], blocked=False, replaced=0, payload_digest=digest))

        self._run(work, budget.deadline)

    # -- step 5

    def restore(self, prepared: Prepared, text: str, budget: Budget) -> str:
        """Restore a reply with this attempt's own issued mappings, in source order. A prepared text with
        no issued mapping (no pseudonymisation) is returned as is. Failure is `guard_unavailable`."""
        if not prepared.issued:
            return text
        issued = prepared.issued

        def work() -> str:
            out = text
            for item in issued:
                out = self._guards.restore(out, item)
            return out

        failed = False
        try:
            return self._run(work, budget.deadline)
        except ProviderError:
            failed = True
        if failed:
            raise ProviderError("guard_unavailable") from None
        return text  # unreachable

    def refusal(self) -> tuple[DataLevel, ModelClearance] | None:
        """The highest scan level and the highest clearance among the destinations refused, or None."""
        if not self._refused_levels:
            return None
        return (highest_level(self._refused_levels),
                max(self._refused_clearances, key=DATA_LEVELS.index))
