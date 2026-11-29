"""inference implementation: one call path in five stages (gate, cache, router, resilience, meter).

`generate`, `decide`, `embed` and `stream` read the runtime, record `started_at`, pass the policy gate,
run the pure pre-flight of the protection layer when the chain holds a destination that is not local,
read the cache when the call is cacheable (decided on the screen level, never before the pre-flight),
run the eligible chain through `run_chain` inside the class's whole-call deadline and hand one meter row
per attempt to the meter.

A non-local attempt calls `prepare`, then `record_send` before every send, then sends exactly the strings
that were scanned and restores its own reply. A local attempt is sent the original text, with no guards
call and no egress record, to a destination verified local at connection time (except the in-process
fake). When every attempt ended in a scan refusal the call is refused as `PolicyBlocked`.

A refused call (`PolicyBlocked`) performs no network I/O and waits on nothing: the gate is pure, the
cache and the adapters are not touched, and the `blocked` row is handed to the meter only from the
`except` path, while the exception is already propagating. The meter only enqueues.

Generated text and decision probabilities are model output: never a deadline, a penalty, an amount,
a threshold or a risk score, and a choice never stands in for a person's confirmation. No log record,
error message or meter row carries a prompt, an option, a reply or a key.
"""
import itertools
import json
import logging
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from kernel.health import ModuleHealth
from modules.inference.adapters.base import (
    Budget,
    ChatCall,
    ChatMessage,
    EmbedCall,
    ImageCall,
    ProviderError,
    SpeakCall,
    TranscribeCall,
)
from modules.inference.cache import NullCache, cache_key, cacheable
from modules.inference.contract import (
    CostReport,
    SCHEMA,
    CallUsage,
    DecideRequest,
    Decision,
    EmbedRequest,
    EmbedResult,
    GenerateRequest,
    GenerateResult,
    ImageReading,
    ModelSpec,
    NoModelAvailable,
    PolicyBlocked,
    READ_IMAGE_LEVEL,
    ReadImageRequest,
    Speech,
    SpeakRequest,
    StreamChunk,
    StreamInterrupted,
    TaskSpec,
    TranscribeRequest,
    Transcription,
)
from modules.inference import vision
from modules.inference.decisions import InvalidDecision, choose, from_logprobs, from_verbalized, instruction, labels
from modules.inference.costs import build_cost_report
from modules.inference.gate import GateResult, gate
from modules.inference.meter import MeterRow, cost_usd
from modules.inference.registry import ModelEntry
from modules.inference.recording import Capture
from modules.inference.protection import Built, CallProtection, Prepared, is_local_destination, request_sources
from modules.inference.limiter import LimiterBusy, Slot
from modules.inference.resilience import Attempt, SlotLike, policy_for, run_chain
from modules.inference.runtime import Runtime, describe, runtime

MAX_TOP_LOGPROBS = 20  # OpenAI-compatible APIs cap top_logprobs here


class _MetricHandler(logging.StreamHandler):
    """Writes to the stderr in force at emit time: a handler installed at import must not pin the stream."""

    def emit(self, record: logging.LogRecord) -> None:
        self.stream = sys.stderr
        super().emit(record)


def _metric_channel() -> logging.Logger:
    """The cost channel, not diagnostics: it owns a handler and pins INFO, because the root logger has
    none and its default WARNING would drop the line before any handler sees it (api, worker)."""
    logger = logging.getLogger("modules.inference.metrics")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = _MetricHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    return logger


metrics_log = _metric_channel()


@dataclass
class _Done:
    """What one successful attempt produced: the operation's payload (also the cache payload) and tokens."""

    payload: dict[str, Any]
    input_tokens: int
    output_tokens: int
    raw_reply: str | None = field(default=None, repr=False)  # as the adapter returned it, before `restore`


# -- meter ---------------------------------------------------------------------------------------


def _record(rt: Runtime, **fields: Any) -> None:
    """Hand one row to the meter. Never raises, never blocks (the meter only enqueues)."""
    try:
        rt.meter.record(MeterRow(**fields))
    except Exception:  # noqa: BLE001 - a measurement can never fail a call
        pass


def _hand_refusal_to_meter(rt: Runtime, exc: PolicyBlocked, operation: str, trace: str) -> None:
    """Called only from the `except PolicyBlocked` path: the exception is already propagating."""
    try:
        spec = rt.registry.task(exc.task)
        _record(rt, trace_id=trace, task=exc.task, operation=operation, priority=spec.priority,
                data_level=exc.level, outcome="blocked", attempt=0)
    except Exception:  # noqa: BLE001
        pass


def _ms(seconds: float) -> int:
    return max(0, round(seconds * 1000))


def _record_attempts(rt: Runtime, attempts, by_id: dict[str, ModelEntry], spec: TaskSpec, operation: str,
                     level, trace: str, done: _Done | None, *, skip_ok: bool = False) -> None:
    for a in attempts:
        if a.ok and skip_ok:
            continue
        if a.error_kind == "busy":  # the model was full: nothing was sent, so no tokens, no cost, no failure
            _record(rt, trace_id=trace, task=spec.task, operation=operation, priority=spec.priority,
                    data_level=level, provider=a.provider, model=a.model_id, outcome="busy", error_kind="busy",
                    attempt=0, latency_ms=a.latency_ms, fallback_used=a.model_id != spec.model)
            continue
        model = by_id.get(a.model_id)
        ins = done.input_tokens if (a.ok and done) else 0
        outs = done.output_tokens if (a.ok and done) else 0
        cost = cost_usd(ins, outs, model.price_in_per_mtok, model.price_out_per_mtok) if model else 0.0
        _record(rt, trace_id=trace, task=spec.task, operation=operation, priority=spec.priority, data_level=level,
                provider=a.provider, model=a.model_id, outcome="ok" if a.ok else "failed", error_kind=a.error_kind,
                attempt=a.attempt, input_tokens=ins, output_tokens=outs, cost_usd=cost, latency_ms=a.latency_ms,
                fallback_used=a.model_id != spec.model)


def _no_model(rt: Runtime, attempts, spec: TaskSpec, operation: str, level, trace: str, started_at: float
              ) -> NoModelAvailable:
    _record(rt, trace_id=trace, task=spec.task, operation=operation, priority=spec.priority, data_level=level,
            outcome="no_model", attempt=0, latency_ms=_ms(rt.clock() - started_at))
    kinds = ",".join(a.error_kind or "unknown" for a in attempts) or "none"
    return NoModelAvailable(f"task {spec.task!r}: no model could serve the call "
                            f"(attempts={len(attempts)}, kinds={kinds})")


# -- recording -----------------------------------------------------------------------------------


def _capture(rt: Runtime, request, operation: str, trace: str, level, reply: str, served: ModelEntry,
             spec: TaskSpec, usage: CallUsage) -> None:
    """Hand the raw request and the pre-restoration reply to the recorder. Never raises, never blocks;
    the recorder redacts in its own thread and drops what it cannot make safe."""
    try:
        known = getattr(request, "known", None)
        rt.recorder.record(Capture(
            trace_id=trace, task=spec.task, operation=operation, level=level,  # type: ignore[arg-type]
            messages=tuple((m.role, m.content, m.level) for m in request.messages),
            options=tuple(getattr(request, "options", None) or ()),
            bidders=tuple(known.bidders) if known else (), persons=tuple(known.persons) if known else (),
            references=tuple(known.references) if known else (),
            max_tokens=getattr(request, "max_tokens", 1024), temperature=getattr(request, "temperature", 0.0),
            reply=reply, model=served.id, provider=served.provider, input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens, cost_usd=usage.cost_usd, latency_ms=usage.latency_ms,
            fallback_used=usage.fallback_used))
    except Exception:  # noqa: BLE001 - recording can never fail a call
        pass


# -- cache ---------------------------------------------------------------------------------------


def _limit(rt: Runtime, deadline: float) -> float:
    return min(rt.settings.cache_timeout_s, deadline - rt.clock())


def _cache_read(rt: Runtime, key: str, deadline: float) -> dict | None:
    limit = _limit(rt, deadline)
    if limit <= 0:
        return None
    try:
        raw = rt.cache.get(key, limit_s=limit)
        if raw is None:
            return None
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("payload"), dict):
            return data
    except Exception:  # noqa: BLE001 - a cache failure or an unparsable value is a miss
        pass
    return None


def _cache_write(rt: Runtime, key: str, provider: str, model: str, payload: dict, deadline: float) -> None:
    limit = _limit(rt, deadline)
    if limit <= 0:
        return
    try:
        value = json.dumps({"provider": provider, "model": model, "payload": payload})
        rt.cache.set(key, value, rt.settings.cache_ttl_s, limit_s=limit)
    except Exception:  # noqa: BLE001
        pass


# -- results -------------------------------------------------------------------------------------


def _make_result(operation: str, task: str, payload: dict[str, Any], usage: CallUsage):
    if operation == "generate":
        return GenerateResult(task=task, text=payload["text"], usage=usage)
    if operation == "decide":
        return Decision(task=task, choice=payload["choice"], probabilities=payload["probabilities"],
                        method=payload["method"], usage=usage)
    if operation == "embed":
        return EmbedResult(task=task, vectors=payload["vectors"], usage=usage)
    if operation == "transcribe":
        return Transcription(task=task, text=payload["text"], language=payload["language"], usage=usage)
    if operation == "read_image":
        return ImageReading(task=task, text=payload["text"], usage=usage)
    if operation == "speak":
        return Speech(task=task, audio=payload["audio"], mime_type=payload["mime_type"], usage=usage)
    raise ValueError(f"unknown operation {operation!r}")


def _adapter(rt: Runtime, model: ModelEntry):
    adapter = rt.adapters.get(model.provider)
    if adapter is None:
        raise ProviderError("not_configured")
    return adapter


# -- builders: the exact strings one model is sent ----------------------------------------------


def _decide_mode(model: ModelEntry, option_count: int) -> str:
    mode = model.decide_mode or "verbalized"
    if mode == "logprobs" and option_count > MAX_TOP_LOGPROBS:
        mode = "verbalized"  # top_logprobs is capped: this call uses the verbalised path
    return mode


def _chat_builder(request, decide: bool):
    """A pure builder: from the (possibly transformed) sources, the messages one model is sent. The
    `ChatMessage`s are made with `model_construct` so that the wire strings are the very objects given."""
    count = len(request.messages)

    def build(model: ModelEntry, sources: tuple[str, ...]) -> Built:
        messages = [ChatMessage.model_construct(role=m.role, content=sources[i])
                    for i, m in enumerate(request.messages)]
        lines: tuple[str, ...] = ()
        sent: tuple[str, ...] | None = None
        if decide:
            options = list(sources[count:])
            messages.append(ChatMessage.model_construct(
                role="user", content=instruction(options, _decide_mode(model, len(options)))))
            lines = tuple(f"[{label}] {option}" for label, option in zip(labels(len(options)), options))
            sent = tuple(options)
        return Built(outbound=messages, wire=tuple(m.content for m in messages), option_lines=lines,
                     sent_options=sent)

    return build


def _embed_builder():
    def build(model: ModelEntry, sources: tuple[str, ...]) -> Built:
        texts = list(sources)
        return Built(outbound=texts, wire=tuple(texts))

    return build


def _audio_builder():
    """The transcribe builder: audio is never text, so it reads no `messages` and has nothing to scan."""

    def build(model: ModelEntry, sources: tuple[str, ...]) -> Built:
        return Built(outbound=[], wire=())

    return build


def _speak_builder():
    def build(model: ModelEntry, sources: tuple[str, ...]) -> Built:
        return Built(outbound=[sources[0]], wire=(sources[0],))

    return build


@dataclass
class _Outbound:
    """What one attempt sends: the object for the adapter, the options as sent, the preparation (None
    for a local destination) and the per-attempt locality flag."""

    outbound: Any = field(repr=False)
    sent_options: tuple[str, ...] | None = field(repr=False)
    prepared: Prepared | None = field(repr=False)
    require_local: bool


def _outbound(rt: Runtime, protection: CallProtection, gated: GateResult, request, model: ModelEntry,
              budget: Budget, build) -> _Outbound:
    """Local destination: the original text, no guards, sent only to an address verified local at
    connection time (the in-process fake opens no socket). Otherwise prepare (scan what is sent), then
    write the egress record, and send exactly what was scanned."""
    if is_local_destination(rt, model):
        built = build(model, request_sources(request))
        return _Outbound(built.outbound, built.sent_options, None,
                         gated.require_local or model.provider != "fake")
    prepared = protection.prepare(model, budget, build)
    protection.record_send(model, prepared, budget)
    return _Outbound(prepared.outbound, prepared.sent_options, prepared, gated.require_local)


# -- concurrency slot ----------------------------------------------------------------------------


def _slot(rt: Runtime, model: ModelEntry, spec: TaskSpec, budget: Budget, hold_until: float | None = None):
    """A place on `model` for this attempt, or `ProviderError("busy")`: the chain moves on, no backoff.

    Taken before anything is prepared or sent, so a refused attempt writes no egress record."""
    now = rt.clock()
    hold_s = None if hold_until is None else max(0.0, hold_until - now)
    lease = rt.limiter.acquire(model, spec.priority, max(0.0, budget.deadline - now), hold_s)
    if lease is None:
        raise ProviderError("busy")
    return lease


def _limited(rt: Runtime, spec: TaskSpec, attempt: Callable[[ModelEntry, Budget], _Done]
             ) -> Callable[[ModelEntry, Budget], _Done]:
    """The attempt, holding a place on its model for the provider call only (never across a backoff sleep)."""
    def run(model: ModelEntry, budget: Budget) -> _Done:
        lease = _slot(rt, model, spec, budget)
        try:
            return attempt(model, budget)
        finally:
            lease.release()

    return run


# -- per-attempt calls ---------------------------------------------------------------------------


def _generate_attempt(rt: Runtime, request: GenerateRequest, spec: TaskSpec, gated: GateResult,
                      protection: CallProtection, build) -> Callable[[ModelEntry, Budget], _Done]:
    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        out = _outbound(rt, protection, gated, request, model, budget, build)
        call = ChatCall.model_construct(model_name=model.name, messages=out.outbound,
                                        max_tokens=request.max_tokens, temperature=request.temperature,
                                        top_logprobs=None, priority=spec.priority, require_local=out.require_local,
                                        request_options=model.request_options)
        reply = _adapter(rt, model).chat(call, budget)
        text = reply.text
        if out.prepared is not None:
            text = protection.restore(out.prepared, text, budget)  # only this attempt's own mappings
        return _Done({"text": text}, reply.input_tokens, reply.output_tokens, raw_reply=reply.text)

    return attempt


def _decide_attempt(rt: Runtime, request: DecideRequest, spec: TaskSpec, gated: GateResult,
                    protection: CallProtection, build) -> Callable[[ModelEntry, Budget], _Done]:
    options = request.options
    lbls = labels(len(options))

    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        mode = _decide_mode(model, len(options))
        use_logprobs = mode == "logprobs"
        out = _outbound(rt, protection, gated, request, model, budget, build)
        call = ChatCall.model_construct(
            model_name=model.name, messages=out.outbound, max_tokens=1 if use_logprobs else 200, temperature=0.0,
            top_logprobs=min(MAX_TOP_LOGPROBS, len(options)) if use_logprobs else None, priority=spec.priority,
            require_local=out.require_local, request_options=model.request_options)
        reply = _adapter(rt, model).chat(call, budget)
        try:
            if use_logprobs:
                wanted = set(lbls)
                position = next((p for p in (reply.top_logprobs or [])
                                 if any(t.strip().upper() in wanted for t in p)), None)
                if position is None:
                    raise InvalidDecision("no position holds a label")
                dist = from_logprobs(position, lbls)
            else:
                sent = list(out.sent_options) if out.sent_options is not None else options
                dist = from_verbalized(reply.text, lbls, sent)
            choice, probabilities = choose(dist, lbls, options)  # always the original options
        except InvalidDecision:
            raise ProviderError("invalid_response") from None
        return _Done({"choice": choice, "probabilities": probabilities, "method": mode},
                     reply.input_tokens, reply.output_tokens, raw_reply=choice)

    return attempt


def _embed_attempt(rt: Runtime, request: EmbedRequest, spec: TaskSpec, gated: GateResult,
                   protection: CallProtection, build) -> Callable[[ModelEntry, Budget], _Done]:
    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        dims = model.dimensions or 0
        out = _outbound(rt, protection, gated, request, model, budget, build)
        call = EmbedCall.model_construct(model_name=model.name, texts=out.outbound, dimensions=dims,
                                         priority=spec.priority, require_local=out.require_local)
        reply = _adapter(rt, model).embed(call, budget)
        vectors = reply.vectors
        if len(vectors) != len(request.texts) or any(len(v) != dims for v in vectors):
            raise ProviderError("invalid_response")
        return _Done({"vectors": vectors}, reply.input_tokens, 0)

    return attempt


def _transcribe_attempt(rt: Runtime, request: TranscribeRequest, spec: TaskSpec, gated: GateResult,
                        protection: CallProtection, build) -> Callable[[ModelEntry, Budget], _Done]:
    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        if is_local_destination(rt, model):
            require_local = gated.require_local or model.provider != "fake"
        else:
            protection.record_audio_send(model, request, budget)  # before the send; a failure sends nothing
            require_local = gated.require_local
        call = TranscribeCall.model_construct(
            model_name=model.name, audio=request.audio, mime_type=request.mime_type, language=request.language,
            priority=spec.priority, require_local=require_local)
        reply = _adapter(rt, model).transcribe(call, budget)
        return _Done({"text": reply.text, "language": reply.language}, 0, 0)

    return attempt


def _speak_metric(spec: TaskSpec, model: ModelEntry, cost: Decimal | None, balance: Decimal | None) -> None:
    """One line per billed attempt: numbers, the task and the model id; never the text or the voice."""
    if cost is not None or balance is not None:
        metrics_log.info("speak_cost task=%s model=%s cost_tnd=%s balance_tnd=%s",
                         spec.task, model.id, cost, balance)


def _read_image_attempt(rt: Runtime, request: ReadImageRequest, spec: TaskSpec, gated: GateResult,
                        protection: CallProtection, build) -> Callable[[ModelEntry, Budget], _Done]:
    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        if request.data_level() != READ_IMAGE_LEVEL:
            raise ProviderError("scan_refused")  # the gate refuses it first; an image is never sent otherwise
        if is_local_destination(rt, model):
            require_local = gated.require_local or model.provider != "fake"
        else:
            protection.record_image_send(model, request, budget)  # before the send; a failure sends nothing
            require_local = gated.require_local
        adapter = _adapter(rt, model)
        read = getattr(adapter, "read_image", None)
        if read is None:
            raise ProviderError("not_configured")
        call = ImageCall.model_construct(
            model_name=model.name, image=request.image, image_sha256=request.image_sha256(),
            mime_type=request.mime_type, instruction=vision.instruction(request.languages),
            max_tokens=request.max_tokens, priority=spec.priority, require_local=require_local,
            request_options=model.request_options)
        reply = read(call, budget)
        return _Done({"text": reply.text}, reply.input_tokens, reply.output_tokens)

    return attempt


def _speak_attempt(rt: Runtime, request: SpeakRequest, spec: TaskSpec, gated: GateResult,
                   protection: CallProtection, build) -> Callable[[ModelEntry, Budget], _Done]:
    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        voice = request.provider_voices.get(model.provider, request.voice)
        adapter = _adapter(rt, model)
        adapter.check_speak(request.language, voice)  # before the egress record and any send
        out = _outbound(rt, protection, gated, request, model, budget, build)
        call = SpeakCall.model_construct(model_name=model.name, text=out.outbound[0], language=request.language,
                                         voice=voice, priority=spec.priority,
                                         require_local=out.require_local)
        try:
            reply = adapter.speak(call, budget)
        except ProviderError as exc:
            # A provider can bill a 2xx the service cannot use (a malformed WAV): that cost still counts.
            _speak_metric(spec, model, exc.cost_tnd, exc.balance_tnd)
            raise
        _speak_metric(spec, model, reply.cost_tnd, reply.balance_tnd)
        return _Done({"audio": reply.audio, "mime_type": reply.mime_type}, 0, 0)

    return attempt


_ATTEMPTS = {"generate": _generate_attempt, "decide": _decide_attempt, "embed": _embed_attempt,
             "transcribe": _transcribe_attempt, "speak": _speak_attempt, "read_image": _read_image_attempt}


def _builder(request, operation: str):
    if operation == "transcribe":
        return _audio_builder()
    if operation == "speak":
        return _speak_builder()
    if operation == "read_image":
        return vision.image_builder()
    return _embed_builder() if operation == "embed" else _chat_builder(request, operation == "decide")


# -- the call path -------------------------------------------------------------------------------


def _gate(rt: Runtime, request, operation: str, trace: str) -> GateResult:
    try:
        return gate(rt, request, operation)
    except PolicyBlocked as exc:
        _hand_refusal_to_meter(rt, exc, operation, trace)
        raise


def _begin(rt: Runtime, request, operation: str, gated: GateResult, spec: TaskSpec, level, trace: str,
           started_at: float, deadline: float):
    """Protection, pre-flight, and the chain left after it. A failed pre-flight writes its one meter row
    and drops the non-local models; with none left the call is refused before any network or cache I/O."""
    protection = CallProtection(rt, spec, request, operation, level, trace, deadline)
    build = _builder(request, operation)
    pre = None if operation in ("transcribe", "read_image") else protection.preflight(gated.eligible, build)
    if pre is not None and pre.failed_kind:
        _record(rt, trace_id=trace, task=spec.task, operation=operation, priority=spec.priority, data_level=level,
                outcome="failed", error_kind=pre.failed_kind, attempt=0)
    eligible = protection.eligible_after(pre, gated.eligible)
    if not eligible:
        kind = pre.failed_kind if pre is not None else None
        raise _no_model(rt, [Attempt("", "", 0, False, kind, 0)], spec, operation, level, trace, started_at)
    return protection, build, pre, eligible


def _fail(rt: Runtime, protection: CallProtection, outcome, by_id: dict[str, ModelEntry], spec: TaskSpec,
          operation: str, level, trace: str, started_at: float) -> Exception:
    """The exception for a chain that served nothing. Attempts skipped after a guards failure write no
    row. When every remaining attempt was a scan refusal the call is refused as `PolicyBlocked`."""
    attempts = [a for a in outcome.attempts if a.error_kind != "guard_skipped"]
    _record_attempts(rt, attempts, by_id, spec, operation, level, trace, None)
    refusal = protection.refusal()
    if attempts and refusal is not None and all(a.error_kind == "scan_refused" for a in attempts):
        exc = PolicyBlocked(spec.task, *refusal)
        _hand_refusal_to_meter(rt, exc, operation, trace)
        return exc
    return _no_model(rt, attempts, spec, operation, level, trace, started_at)


def _task_policy(rt: Runtime, spec, request):
    """The class policy, with the task's attempt limit and the request's own deadline applied."""
    policy = policy_for(spec.priority, rt.settings)
    if spec.max_attempts is not None:
        policy = replace(policy, max_attempts=spec.max_attempts)
    deadline_s = getattr(request, "deadline_s", None)
    if deadline_s is not None:
        policy = replace(policy, call_s=min(policy.call_s, deadline_s))
    return policy


def _acquirer(rt: Runtime, priority: str) -> Callable[[ModelEntry, str, float], Slot]:
    """The slot taker `run_chain` calls before each attempt: the backend is the model's provider key.

    A live call waits at most `queue_wait_max_s` (and never past the call's deadline); a background call
    waits up to the call's deadline. `busy` when no slot came in time. A background call on a backend
    whose adapter cannot abort carries the `background_hold_max_s` bound."""

    def acquire(model: ModelEntry, _priority: str, deadline: float) -> Slot:
        wait_until = deadline if priority == "background" else min(deadline, rt.clock() + rt.settings.queue_wait_max_s)
        can_abort = getattr(rt.adapters.get(model.provider), "supports_abort", False)
        hold = None if can_abort else rt.settings.background_hold_max_s
        try:
            return rt.limiters.acquire(model.provider, priority, wait_until, hold_max_s=hold)  # type: ignore[arg-type]
        except LimiterBusy:
            raise ProviderError("busy") from None

    return acquire


def _serve(request, operation: str):
    rt = runtime()
    started_at = rt.clock()
    trace = uuid4().hex
    gated = _gate(rt, request, operation, trace)
    spec = rt.registry.task(request.task)
    policy = _task_policy(rt, spec, request)
    deadline = started_at + policy.call_s
    level = gated.level
    by_id = {m.id: m for m in gated.eligible}
    protection, build, pre, eligible = _begin(rt, request, operation, gated, spec, level, trace, started_at,
                                              deadline)

    key = None
    if operation not in ("transcribe", "speak") and not isinstance(rt.cache, NullCache) and protection.cache_allowed(
            pre, operation, request.temperature if operation == "generate" else None):
        key = cache_key(operation=operation, fingerprint=rt.registry.fingerprint(request.task),
                        request_json=vision.cache_identity(request) if operation == "read_image"
                        else request.model_dump_json(exclude={"known", "deadline_s"}))
        hit = _cache_read(rt, key, deadline)
        if hit is not None:
            try:
                usage = CallUsage(provider=hit["provider"], model=hit["model"],
                                  latency_ms=_ms(rt.clock() - started_at), cached=True, trace_id=trace)
                result = _make_result(operation, request.task, hit["payload"], usage)
            except Exception:  # noqa: BLE001 - an unusable stored value is a miss
                result = None
            if result is not None:
                _record(rt, trace_id=trace, task=spec.task, operation=operation, priority=spec.priority,
                        data_level=level, provider=usage.provider, model=usage.model, outcome="cached",
                        latency_ms=usage.latency_ms)
                return result

    attempt = _limited(rt, spec, _ATTEMPTS[operation](rt, request, spec, gated, protection, build))
    outcome = run_chain(eligible, attempt, policy,
                        started_at=started_at, model_id=lambda m: m.id, provider=lambda m: m.provider,
                        clock=rt.clock, sleep=rt.sleep, acquire=_acquirer(rt, spec.priority))
    done: _Done | None = outcome.value
    if done is None or outcome.served_by is None:
        raise _fail(rt, protection, outcome, by_id, spec, operation, level, trace, started_at)
    _record_attempts(rt, [a for a in outcome.attempts if a.error_kind != "guard_skipped"], by_id, spec, operation,
                     level, trace, done)
    served = outcome.served_by
    usage = CallUsage(
        provider=served.provider, model=served.id, input_tokens=done.input_tokens, output_tokens=done.output_tokens,
        cost_usd=cost_usd(done.input_tokens, done.output_tokens, served.price_in_per_mtok, served.price_out_per_mtok),
        latency_ms=_ms(rt.clock() - started_at), fallback_used=served.id != spec.model, trace_id=trace)
    result = _make_result(operation, request.task, done.payload, usage)
    if done.raw_reply is not None and operation in ("generate", "decide"):  # never on the cache path above
        _capture(rt, request, operation, trace, level, done.raw_reply, served, spec, usage)
    if key is not None and protection.cache_write_allowed():
        _cache_write(rt, key, served.provider, served.id, done.payload, deadline)
    return result


def generate(request: GenerateRequest) -> GenerateResult:
    return _serve(request, "generate")


def decide(request: DecideRequest) -> Decision:
    return _serve(request, "decide")


def embed(request: EmbedRequest) -> EmbedResult:
    return _serve(request, "embed")


# -- streaming -----------------------------------------------------------------------------------


def _close(it: Any) -> None:
    closer = getattr(it, "close", None)
    if closer is not None:
        try:
            closer()
        except Exception:  # noqa: BLE001
            pass


class _ChunkStream:
    """Iterator of `StreamChunk`s over an open provider stream. Closing it (also when garbage collected)
    closes the provider stream and records the call."""

    def __init__(self, rt: Runtime, spec: TaskSpec, level, trace: str, started_at: float, deadline: float,
                 served: ModelEntry, attempt_no: int, source: Iterator, first, lease, slot: SlotLike,
                 request=None) -> None:
        self._lease = lease  # the place on the model, held until the stream ends one way or another
        self._slot = slot  # held until the stream ends, is closed or is dropped; never freed at the first chunk
        self._rt, self._spec, self._level, self._trace = rt, spec, level, trace
        self._request = request
        self._text: list[str] = []
        self._started_at, self._deadline = started_at, deadline
        self._served, self._attempt_no = served, attempt_no
        self._source = source
        self._events = itertools.chain([first], source)
        self._index = 0
        self._finished = False

    def __iter__(self) -> "_ChunkStream":
        return self

    def _row(self, outcome: str, kind: str | None, ins: int = 0, outs: int = 0) -> None:
        s = self._served
        _record(self._rt, trace_id=self._trace, task=self._spec.task, operation="stream",
                priority=self._spec.priority, data_level=self._level, provider=s.provider, model=s.id,
                outcome=outcome, error_kind=kind, attempt=self._attempt_no, input_tokens=ins, output_tokens=outs,
                cost_usd=cost_usd(ins, outs, s.price_in_per_mtok, s.price_out_per_mtok),
                latency_ms=_ms(self._rt.clock() - self._started_at), fallback_used=s.id != self._spec.model)

    def _capture(self, usage: CallUsage) -> None:
        if self._request is not None:
            _capture(self._rt, self._request, "stream", self._trace, self._level, "".join(self._text),
                     self._served, self._spec, usage)

    def _end(self) -> None:
        self._finished = True
        _close(self._source)
        self._slot.release()
        self._lease.release()

    def _interrupt(self, kind: str) -> StreamInterrupted:
        self._end()
        self._row("interrupted", kind)
        return StreamInterrupted(f"stream of task {self._spec.task!r} interrupted ({kind})")

    def __next__(self) -> StreamChunk:
        if self._finished:
            raise StopIteration
        if self._rt.clock() > self._deadline:
            raise self._interrupt("deadline")
        kind = None
        try:
            event = next(self._events)
        except StopIteration:
            kind = "invalid_response"
        except ProviderError as exc:
            kind = exc.kind
        except Exception:  # noqa: BLE001
            kind = "unexpected"
        if kind is not None:
            raise self._interrupt(kind)
        if event.done:
            ins, outs = event.input_tokens or 0, event.output_tokens or 0
            s = self._served
            usage = CallUsage(
                provider=s.provider, model=s.id, input_tokens=ins, output_tokens=outs,
                cost_usd=cost_usd(ins, outs, s.price_in_per_mtok, s.price_out_per_mtok),
                latency_ms=_ms(self._rt.clock() - self._started_at), fallback_used=s.id != self._spec.model,
                trace_id=self._trace)
            self._end()
            self._row("ok", None, ins, outs)
            self._capture(usage)
            return StreamChunk(task=self._spec.task, index=self._index, text="", done=True, usage=usage)
        chunk = StreamChunk(task=self._spec.task, index=self._index, text=event.text)
        self._text.append(event.text)
        self._index += 1
        return chunk

    def close(self) -> None:
        """Early close by the consumer: the provider stream is closed and the call recorded (tokens unknown)."""
        if self._finished:
            return
        self._end()
        self._row("ok", None)
        s = self._served
        self._capture(CallUsage(provider=s.provider, model=s.id, latency_ms=_ms(self._rt.clock() - self._started_at),
                                fallback_used=s.id != self._spec.model, trace_id=self._trace))

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:  # noqa: BLE001
            pass


def stream(request: GenerateRequest) -> Iterator[StreamChunk]:
    """Not a generator function: the gate and the first event run on the call itself, so a refusal or
    `NoModelAvailable` is raised here, before any iteration."""
    rt = runtime()
    started_at = rt.clock()
    trace = uuid4().hex
    gated = _gate(rt, request, "stream", trace)
    spec = rt.registry.task(request.task)
    policy = _task_policy(rt, spec, request)
    deadline = started_at + policy.call_s
    by_id = {m.id: m for m in gated.eligible}
    protection, build, _pre, eligible = _begin(rt, request, "stream", gated, spec, gated.level, trace, started_at,
                                               deadline)

    def attempt(model: ModelEntry, budget: Budget):
        lease = _slot(rt, model, spec, budget, hold_until=deadline)  # kept until the stream ends
        try:
            out = _outbound(rt, protection, gated, request, model, budget, build)
            call = ChatCall.model_construct(model_name=model.name, messages=out.outbound,
                                            max_tokens=request.max_tokens, temperature=request.temperature,
                                            top_logprobs=None, priority=spec.priority,
                                            require_local=out.require_local, request_options=model.request_options)
            source = iter(_adapter(rt, model).chat_stream(call, budget, stream_deadline=deadline))
            try:
                first = next(source)
            except StopIteration:
                _close(source)
                raise ProviderError("invalid_response") from None
            except BaseException:
                _close(source)
                raise
        except BaseException:
            lease.release()
            raise
        return source, first, lease

    outcome = run_chain(eligible, attempt, policy, started_at=started_at, model_id=lambda m: m.id,
                        provider=lambda m: m.provider, clock=rt.clock, sleep=rt.sleep,
                        acquire=_acquirer(rt, spec.priority), adopt=lambda value, slot: (*value, slot))
    if outcome.value is None or outcome.served_by is None:
        raise _fail(rt, protection, outcome, by_id, spec, "stream", gated.level, trace, started_at)
    _record_attempts(rt, [a for a in outcome.attempts if a.error_kind != "guard_skipped"], by_id, spec, "stream",
                     gated.level, trace, None, skip_ok=True)
    source, first, lease, slot = outcome.value
    try:
        return _ChunkStream(rt, spec, gated.level, trace, started_at, deadline, outcome.served_by,
                            outcome.attempts[-1].attempt, source, first, lease, slot, request)
    except BaseException:
        slot.release()
        lease.release()
        raise


# -- the rest ------------------------------------------------------------------------------------


def transcribe(request: TranscribeRequest) -> Transcription:
    return _serve(request, "transcribe")


def read_image(request: ReadImageRequest) -> ImageReading:
    return _serve(request, "read_image")


def speak(request: SpeakRequest) -> Speech:
    return _serve(request, "speak")


def cost_report(since: datetime | None = None) -> CostReport:
    rt = runtime()
    return build_cost_report(rt.meter.totals(since), rt.registry, since, datetime.now(UTC))


def list_tasks() -> list[TaskSpec]:
    return runtime().registry.list_tasks()


def list_models() -> list[ModelSpec]:
    return runtime().registry.list_models()


def health() -> ModuleHealth:
    """`ok` with counts and flags, or `down` with the class name of the failure. Never `stub`."""
    try:
        return ModuleHealth(module="inference", status="ok", db_schema=SCHEMA, details=describe(runtime()))
    except Exception as exc:  # noqa: BLE001
        return ModuleHealth(module="inference", status="down", db_schema=SCHEMA,
                            details={"error": type(exc).__name__})


# -- recordings ----------------------------------------------------------------------------------


def recordings(since=None, limit: int = 1000):
    """Recorded calls, newest first, already redacted."""
    return runtime().recording_store.list(since, limit)


def purge_recordings(now=None) -> int:
    """Delete recordings past the retention window; runs whatever the recording setting."""
    from datetime import UTC, datetime

    from modules.inference.recording_store import retention_cutoff
    rt = runtime()
    moment = now or datetime.now(UTC)
    return rt.recording_store.purge(retention_cutoff(moment, rt.settings.recording_retention_days))


def recording_stats():
    """Queue, stored and dropped counts of this process's recorder."""
    return runtime().recorder.stats()


def replay(ids=None, registry_path=None, limit: int = 100):
    """Replay recordings against `registry_path` (default: the registry in force) and compare."""
    from modules.inference import replay as replaying
    rt = runtime()
    if ids is not None and not ids:
        found = []  # an explicit empty selection reads nothing
    else:
        found = rt.recording_store.list(None, max(1, min(limit, 10_000)) if ids is None else 10_000)
        if ids is not None:
            wanted = set(ids)
            found = [r for r in found if r.id in wanted]
    found.sort(key=lambda r: r.id)
    return replaying.build_report(found, registry_path or rt.settings.registry_path, rt)
