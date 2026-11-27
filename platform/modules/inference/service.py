"""inference implementation: one call path in five stages (gate, cache, router, resilience, meter).

`generate`, `decide`, `embed` and `stream` read the runtime, record `started_at`, pass the policy gate,
read the cache when the call is cacheable (public or internal only), run the eligible chain through
`run_chain` inside the class's whole-call deadline and hand one meter row per attempt to the meter.

A refused call (`PolicyBlocked`) performs no network I/O and waits on nothing: the gate is pure, the
cache and the adapters are not touched, and the `blocked` row is handed to the meter only from the
`except` path, while the exception is already propagating. The meter only enqueues.

Generated text and decision probabilities are model output: never a deadline, a penalty, an amount,
a threshold or a risk score, and a choice never stands in for a person's confirmation. No log record,
error message or meter row carries a prompt, an option, a reply or a key.
"""
import itertools
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from kernel.health import ModuleHealth
from modules.inference.adapters.base import Budget, ChatCall, ChatMessage, EmbedCall, ProviderError
from modules.inference.cache import NullCache, cache_key, cacheable
from modules.inference.contract import (
    SCHEMA,
    CallUsage,
    DecideRequest,
    Decision,
    EmbedRequest,
    EmbedResult,
    GenerateRequest,
    GenerateResult,
    ModelSpec,
    NoModelAvailable,
    PolicyBlocked,
    StreamChunk,
    StreamInterrupted,
    TaskSpec,
)
from modules.inference.decisions import InvalidDecision, choose, from_logprobs, from_verbalized, instruction, labels
from modules.inference.gate import GateResult, gate
from modules.inference.meter import MeterRow, cost_usd
from modules.inference.registry import ModelEntry
from modules.inference.resilience import policy_for, run_chain
from modules.inference.runtime import Runtime, describe, runtime

MAX_TOP_LOGPROBS = 20  # OpenAI-compatible APIs cap top_logprobs here


def _planned(fn: str):
    raise NotImplementedError(f"inference.{fn} is planned, not built yet")


@dataclass
class _Done:
    """What one successful attempt produced: the operation's payload (also the cache payload) and tokens."""

    payload: dict[str, Any]
    input_tokens: int
    output_tokens: int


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
    return EmbedResult(task=task, vectors=payload["vectors"], usage=usage)


def _messages(request) -> list[ChatMessage]:
    return [ChatMessage(role=m.role, content=m.content) for m in request.messages]


def _adapter(rt: Runtime, model: ModelEntry):
    adapter = rt.adapters.get(model.provider)
    if adapter is None:
        raise ProviderError("not_configured")
    return adapter


# -- per-attempt calls ---------------------------------------------------------------------------


def _generate_attempt(rt: Runtime, request: GenerateRequest, spec: TaskSpec, gated: GateResult
                      ) -> Callable[[ModelEntry, Budget], _Done]:
    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        call = ChatCall(model_name=model.name, messages=_messages(request), max_tokens=request.max_tokens,
                        temperature=request.temperature, priority=spec.priority, require_local=gated.require_local)
        reply = _adapter(rt, model).chat(call, budget)
        return _Done({"text": reply.text}, reply.input_tokens, reply.output_tokens)

    return attempt


def _decide_attempt(rt: Runtime, request: DecideRequest, spec: TaskSpec, gated: GateResult
                    ) -> Callable[[ModelEntry, Budget], _Done]:
    options = request.options
    lbls = labels(len(options))

    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        mode = model.decide_mode or "verbalized"
        if mode == "logprobs" and len(options) > MAX_TOP_LOGPROBS:
            mode = "verbalized"  # top_logprobs is capped: this call uses the verbalised path
        use_logprobs = mode == "logprobs"
        messages = [*_messages(request), ChatMessage(role="user", content=instruction(options, mode))]
        call = ChatCall(model_name=model.name, messages=messages, max_tokens=1 if use_logprobs else 200,
                        temperature=0.0, top_logprobs=min(MAX_TOP_LOGPROBS, len(options)) if use_logprobs else None,
                        priority=spec.priority, require_local=gated.require_local)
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
                dist = from_verbalized(reply.text, lbls, options)
            choice, probabilities = choose(dist, lbls, options)
        except InvalidDecision:
            raise ProviderError("invalid_response") from None
        return _Done({"choice": choice, "probabilities": probabilities, "method": mode},
                     reply.input_tokens, reply.output_tokens)

    return attempt


def _embed_attempt(rt: Runtime, request: EmbedRequest, spec: TaskSpec, gated: GateResult
                   ) -> Callable[[ModelEntry, Budget], _Done]:
    def attempt(model: ModelEntry, budget: Budget) -> _Done:
        dims = model.dimensions or 0
        call = EmbedCall(model_name=model.name, texts=request.texts, dimensions=dims, priority=spec.priority,
                         require_local=gated.require_local)
        reply = _adapter(rt, model).embed(call, budget)
        vectors = reply.vectors
        if len(vectors) != len(request.texts) or any(len(v) != dims for v in vectors):
            raise ProviderError("invalid_response")
        return _Done({"vectors": vectors}, reply.input_tokens, 0)

    return attempt


_ATTEMPTS = {"generate": _generate_attempt, "decide": _decide_attempt, "embed": _embed_attempt}


# -- the call path -------------------------------------------------------------------------------


def _gate(rt: Runtime, request, operation: str, trace: str) -> GateResult:
    try:
        return gate(rt, request, operation)
    except PolicyBlocked as exc:
        _hand_refusal_to_meter(rt, exc, operation, trace)
        raise


def _serve(request, operation: str):
    rt = runtime()
    started_at = rt.clock()
    trace = uuid4().hex
    gated = _gate(rt, request, operation, trace)
    spec = rt.registry.task(request.task)
    policy = policy_for(spec.priority, rt.settings)
    deadline = started_at + policy.call_s
    level = gated.level
    by_id = {m.id: m for m in gated.eligible}

    key = None
    if not isinstance(rt.cache, NullCache) and cacheable(
            operation, level, temperature=request.temperature if operation == "generate" else None):
        key = cache_key(operation=operation, fingerprint=rt.registry.fingerprint(request.task),
                        request_json=request.model_dump_json())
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

    outcome = run_chain(gated.eligible, _ATTEMPTS[operation](rt, request, spec, gated), policy,
                        started_at=started_at, model_id=lambda m: m.id, provider=lambda m: m.provider,
                        clock=rt.clock, sleep=rt.sleep)
    done: _Done | None = outcome.value
    _record_attempts(rt, outcome.attempts, by_id, spec, operation, level, trace, done)
    if done is None or outcome.served_by is None:
        raise _no_model(rt, outcome.attempts, spec, operation, level, trace, started_at)
    served = outcome.served_by
    usage = CallUsage(
        provider=served.provider, model=served.id, input_tokens=done.input_tokens, output_tokens=done.output_tokens,
        cost_usd=cost_usd(done.input_tokens, done.output_tokens, served.price_in_per_mtok, served.price_out_per_mtok),
        latency_ms=_ms(rt.clock() - started_at), fallback_used=served.id != spec.model, trace_id=trace)
    result = _make_result(operation, request.task, done.payload, usage)
    if key is not None:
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
                 served: ModelEntry, attempt_no: int, source: Iterator, first) -> None:
        self._rt, self._spec, self._level, self._trace = rt, spec, level, trace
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

    def _interrupt(self, kind: str) -> StreamInterrupted:
        self._finished = True
        _close(self._source)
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
            self._finished = True
            _close(self._source)
            self._row("ok", None, ins, outs)
            return StreamChunk(task=self._spec.task, index=self._index, text="", done=True, usage=usage)
        chunk = StreamChunk(task=self._spec.task, index=self._index, text=event.text)
        self._index += 1
        return chunk

    def close(self) -> None:
        """Early close by the consumer: the provider stream is closed and the call recorded (tokens unknown)."""
        if self._finished:
            return
        self._finished = True
        _close(self._source)
        self._row("ok", None)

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
    policy = policy_for(spec.priority, rt.settings)
    deadline = started_at + policy.call_s
    by_id = {m.id: m for m in gated.eligible}

    def attempt(model: ModelEntry, budget: Budget):
        call = ChatCall(model_name=model.name, messages=_messages(request), max_tokens=request.max_tokens,
                        temperature=request.temperature, priority=spec.priority, require_local=gated.require_local)
        source = iter(_adapter(rt, model).chat_stream(call, budget, stream_deadline=deadline))
        try:
            first = next(source)
        except StopIteration:
            _close(source)
            raise ProviderError("invalid_response") from None
        except BaseException:
            _close(source)
            raise
        return source, first

    outcome = run_chain(gated.eligible, attempt, policy, started_at=started_at, model_id=lambda m: m.id,
                        provider=lambda m: m.provider, clock=rt.clock, sleep=rt.sleep)
    _record_attempts(rt, outcome.attempts, by_id, spec, "stream", gated.level, trace, None, skip_ok=True)
    if outcome.value is None or outcome.served_by is None:
        raise _no_model(rt, outcome.attempts, spec, "stream", gated.level, trace, started_at)
    source, first = outcome.value
    return _ChunkStream(rt, spec, gated.level, trace, started_at, deadline, outcome.served_by,
                        outcome.attempts[-1].attempt, source, first)


# -- the rest ------------------------------------------------------------------------------------


def transcribe(request):
    _planned("transcribe")


def speak(request):
    _planned("speak")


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
