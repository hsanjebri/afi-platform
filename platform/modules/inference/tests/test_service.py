"""Service tests over the in-process FakeAdapter, a memory cache and a memory meter. Fake values only."""
import json
import math
import sys
import threading
import time

import pytest

from kernel.config import InferenceSettings, Settings
from modules.inference.adapters.base import ChatReply, EmbedReply
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.cache import BoundedCache, MemoryCache
from modules.inference.contract import (
    DecideRequest,
    EmbedRequest,
    GenerateRequest,
    NoModelAvailable,
    OperationMismatch,
    PolicyBlocked,
    UnknownTask,
)
from modules.inference.contract import decide, embed, generate, list_models, list_tasks
from modules.inference.meter import AsyncMeter, MemorySink, NullMeter
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry

SECRET = "SECRET-PROMPT-TEXT-42"
PUBLIC = [{"role": "user", "content": SECRET, "level": "public"}]
CONFIDENTIAL = [{"role": "user", "content": SECRET, "level": "confidential"}]
UNLABELLED = [{"role": "user", "content": SECRET}]
OPTIONS = ["alpha-option", "beta-option", "gamma-option"]


def _tasks():
    return [
        {"task": "proc.gen", "operation": "generate", "priority": "live", "model": "fake.a", "fallbacks": ["fake.b"]},
        {"task": "proc.bgq", "operation": "generate", "priority": "background", "model": "fake.a"},
        {"task": "proc.pick", "operation": "decide", "priority": "live", "model": "fake.a", "fallbacks": ["fake.b"]},
        {"task": "proc.pickv", "operation": "decide", "priority": "live", "model": "fake.b"},
        {"task": "proc.emb", "operation": "embed", "priority": "background", "model": "fake.a",
         "fallbacks": ["fake.b"]},
        {"task": "proc.low", "operation": "generate", "priority": "live", "model": "fake.low"},
    ]


def _models(**a_extra):
    return [
        fake_model("fake.a", decide_mode="logprobs", **a_extra),
        fake_model("fake.b", decide_mode="verbalized"),
        fake_model("fake.low", clearance="internal"),
    ]


class Harness:
    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.runtimes = []
        self.releases = []

    def release(self) -> threading.Event:
        event = threading.Event()
        self.releases.append(event)
        return event

    def build(self, *, script=None, adapter=None, cache=None, meter=None, sink=None, models=None, subdir="r",
              tasks=None, thresholds=None, **settings_kw):
        directory = self.tmp_path / subdir
        directory.mkdir(exist_ok=True)
        path = write_registry(directory, models or _models(), tasks or _tasks(), thresholds=thresholds)
        settings_kw.setdefault("recording_store", "memory")
        settings_kw.setdefault("live_backoff_s", 0.01)
        settings_kw.setdefault("background_backoff_s", 0.01)
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False, **settings_kw))
        adapter = adapter or FakeAdapter(script)
        if meter is None:
            sink = sink or MemorySink()
            meter = AsyncMeter(sink, flush_interval_s=0.05)
        rt = build_runtime(settings, adapters={"fake": adapter}, cache=cache, meter=meter)
        self.runtimes.append(rt)
        rt.test_sink, rt.test_adapter = sink, adapter
        return rt

    def close(self):
        for event in self.releases:
            event.set()
        for rt in self.runtimes:
            shutdown(rt, timeout_s=0.5)


@pytest.fixture
def harness(tmp_path):
    h = Harness(tmp_path)
    yield h
    h.close()


def gen(task="proc.gen", messages=PUBLIC, **kw):
    return GenerateRequest(task=task, messages=messages, **kw)


def pick(task="proc.pick", options=OPTIONS, messages=PUBLIC, options_level="public"):
    return DecideRequest(task=task, messages=messages, options=options, options_level=options_level)


def rows_of(rt):
    rt.meter.flush(2.0)
    return rt.test_sink.rows


def test_generate_returns_text_usage_and_trace(harness):
    rt = harness.build()
    with use_runtime(rt):
        result = generate(gen())
    assert result.task == "proc.gen" and result.text.startswith("fake-")
    u = result.usage
    assert (u.provider, u.model, u.cached, u.fallback_used) == ("fake", "fake.a", False, False)
    assert len(u.trace_id) == 32 and int(u.trace_id, 16) >= 0
    assert u.input_tokens == 1 and u.output_tokens == 1 and u.latency_ms >= 0


def test_blocked_row_is_handed_to_the_meter_after_the_raise(harness):
    seen = []

    class Spy(NullMeter):
        def record(self, row):
            seen.append((sys.exc_info()[0], row))

    rt = harness.build(meter=Spy())
    with use_runtime(rt):
        with pytest.raises(PolicyBlocked) as caught:
            generate(gen("proc.low", CONFIDENTIAL))
        assert caught.value.task == "proc.low"
        assert len(seen) == 1
        exc_type, row = seen[0]
        assert exc_type is PolicyBlocked  # recorded while the exception was propagating
        assert row.outcome == "blocked" and row.task == "proc.low" and row.data_level == "confidential"
        assert row.provider is None and row.model is None
        assert SECRET not in json.dumps(row.model_dump())
        seen.clear()
        with pytest.raises(UnknownTask):
            generate(gen("proc.nothing"))
        with pytest.raises(OperationMismatch):
            generate(gen("proc.pick"))
        assert seen == []  # only a policy refusal is metered


def test_refusal_waits_on_nothing(harness):
    release = harness.release()

    class SlowSink(MemorySink):
        def write(self, rows):
            release.wait(5)
            super().write(rows)

    class BlockingInner:
        def __init__(self):
            self.calls = 0

        def get(self, key):
            self.calls += 1
            release.wait(5)

        def set(self, key, value, ttl_s):
            self.calls += 1
            release.wait(5)

    inner = BlockingInner()
    rt = harness.build(sink=SlowSink(), cache=BoundedCache(inner, breaker_s=10))
    with use_runtime(rt):
        started = time.monotonic()
        with pytest.raises(PolicyBlocked):
            generate(gen("proc.low", CONFIDENTIAL))
        assert time.monotonic() - started < 0.2
    assert inner.calls == 0
    assert rt.test_adapter.calls == []


def test_fallback_on_retryable_and_non_retryable_failures(harness):
    rt = harness.build(script={"fake.a": ["fail:server"]})
    with use_runtime(rt):
        result = generate(gen())
    assert result.usage.model == "fake.b" and result.usage.fallback_used is True
    assert [c[1] for c in rt.test_adapter.calls] == ["fake.a", "fake.a", "fake.b"]  # retried, then fell back

    rt2 = harness.build(script={"fake.a": ["fail:auth"]}, subdir="r2")
    with use_runtime(rt2):
        result = generate(gen())
    assert result.usage.model == "fake.b" and result.usage.fallback_used is True
    assert [c[1] for c in rt2.test_adapter.calls] == ["fake.a", "fake.b"]  # not retried


def test_all_models_fail_raises_no_model_available_with_no_payload_in_text(harness):
    rt = harness.build(script={"fake.a": ["fail:auth"], "fake.b": ["fail:client"]})
    with use_runtime(rt):
        with pytest.raises(NoModelAvailable) as caught:
            generate(gen())
    text = str(caught.value)
    assert "proc.gen" in text and "attempts=2" in text and "auth" in text and "client" in text
    assert SECRET not in text and SECRET not in repr(caught.value)


def test_confidential_call_never_touches_the_cache(harness):
    inner = MemoryCache()
    rt = harness.build(cache=BoundedCache(inner, breaker_s=10))
    with use_runtime(rt):
        generate(gen(messages=CONFIDENTIAL))
        generate(gen(messages=UNLABELLED))
        list(rt_stream(gen(messages=PUBLIC)))
        decide(pick(options_level=None))  # unlabelled options are confidential
        embed(EmbedRequest(task="proc.emb", texts=["x"], level="confidential"))
    assert inner.gets == 0 and inner.sets == 0


def rt_stream(request):
    from modules.inference.contract import stream
    return stream(request)


def test_public_call_is_served_from_cache_the_second_time(harness):
    inner = MemoryCache()
    rt = harness.build(cache=BoundedCache(inner, breaker_s=10))
    with use_runtime(rt):
        first = generate(gen())
        second = generate(gen())
    assert first.usage.cached is False and second.usage.cached is True
    assert second.text == first.text
    u = second.usage
    assert (u.provider, u.model, u.input_tokens, u.output_tokens, u.cost_usd) == ("fake", "fake.a", 0, 0, 0.0)
    assert u.trace_id != first.usage.trace_id
    assert len(rt.test_adapter.calls) == 1
    assert [r.outcome for r in rows_of(rt)] == ["ok", "cached"]


def test_temperature_above_zero_is_not_cached(harness):
    inner = MemoryCache()
    rt = harness.build(cache=BoundedCache(inner, breaker_s=10))
    with use_runtime(rt):
        generate(gen(temperature=0.7))
        second = generate(gen(temperature=0.7))
    assert inner.gets == 0 and inner.sets == 0 and second.usage.cached is False


def test_configuration_change_invalidates_cache(harness):
    inner = MemoryCache()
    rt1 = harness.build(cache=BoundedCache(inner, breaker_s=10), subdir="one")
    with use_runtime(rt1):
        assert generate(gen()).usage.cached is False
        assert generate(gen()).usage.cached is True
    rt2 = harness.build(cache=BoundedCache(inner, breaker_s=10), subdir="two", models=_models(price_in_per_mtok=1.0))
    with use_runtime(rt2):
        assert generate(gen()).usage.cached is False  # the registry changed: another key


def test_blocking_cache_does_not_extend_the_call_beyond_its_bound(harness):
    release = harness.release()

    class BlockingInner:
        def __init__(self):
            self.calls = 0

        def get(self, key):
            self.calls += 1
            release.wait(5)

        def set(self, key, value, ttl_s):
            self.calls += 1
            release.wait(5)

    inner = BlockingInner()
    rt = harness.build(cache=BoundedCache(inner, breaker_s=30), live_call_s=1.0, live_attempt_s=1.0)
    with use_runtime(rt):
        started = time.monotonic()
        result = generate(gen())
        elapsed = time.monotonic() - started
        assert result.text.startswith("fake-")
        assert elapsed < 1.0 + 1.0 and elapsed < 0.6
        calls = inner.calls
        started = time.monotonic()
        generate(gen())
        assert time.monotonic() - started < 0.3
    assert inner.calls == calls == 1  # the breaker kept the inner cache out of the second call


def test_cache_time_counts_against_the_call_deadline(harness):
    release = harness.release()

    class BlockingInner:
        def get(self, key):
            release.wait(5)

        def set(self, key, value, ttl_s):
            release.wait(5)

    rt = harness.build(cache=BoundedCache(BlockingInner(), breaker_s=30), cache_timeout_s=2.0,
                       live_call_s=0.5, live_attempt_s=0.5)
    timer = threading.Timer(0.3, release.set)  # the cache answers late, but inside the call budget
    with use_runtime(rt):
        started = time.monotonic()
        timer.start()
        try:
            result = generate(gen())
        finally:
            timer.cancel()
        elapsed = time.monotonic() - started
    assert result.text.startswith("fake-")
    assert elapsed < 1.0
    (call,) = rt.test_adapter.calls
    # the chain's clock starts with the call, not after the cache step: ~0.3 s were already spent
    assert call[2].deadline <= started + 0.5 + 0.1


def test_meter_whose_record_raises_does_not_fail_the_call(harness):
    class RaisingMeter:
        def __init__(self):
            self.attempts = 0

        def record(self, row):
            self.attempts += 1
            raise RuntimeError("meter is broken")

        def flush(self, timeout_s=2.0):
            pass

        def close(self, timeout_s=2.0):
            pass

        def stats(self):
            return {}

    meter = RaisingMeter()
    rt = harness.build(meter=meter)
    with use_runtime(rt):
        assert generate(gen()).text.startswith("fake-")
        with pytest.raises(PolicyBlocked):
            generate(gen("proc.low", CONFIDENTIAL))
    assert meter.attempts >= 2  # the success and the refusal were both handed over, and both raised


def test_decide_keys_equal_the_options(harness):
    rt = harness.build()
    with use_runtime(rt):
        by_logprobs = decide(pick("proc.pick"))
        by_text = decide(pick("proc.pickv"))
    assert (by_logprobs.method, by_text.method) == ("logprobs", "verbalized")
    for d in (by_logprobs, by_text):
        assert set(d.probabilities) == set(OPTIONS)
        assert abs(sum(d.probabilities.values()) - 1.0) < 1e-9
        assert all(0.0 <= p <= 1.0 for p in d.probabilities.values())
        best = max(OPTIONS, key=lambda o: (d.probabilities[o], -OPTIONS.index(o)))
        assert d.choice == best


def test_invalid_decision_answer_falls_back(harness):
    rt = harness.build(script={"fake.a": ["reply:banana"]})
    with use_runtime(rt):
        d = decide(pick())
    assert d.usage.model == "fake.b" and d.usage.fallback_used is True and d.method == "verbalized"
    assert [c[1] for c in rt.test_adapter.calls] == ["fake.a", "fake.b"]  # invalid_response is not retried


class Recorder(FakeAdapter):
    """Keeps the provider-side calls; `reply` maps a model name to a fixed ChatReply."""

    def __init__(self, script=None, reply=None):
        super().__init__(script)
        self.chat_calls = []
        self.reply = reply or {}

    def chat(self, call, budget):
        self.chat_calls.append(call)
        if call.model_name in self.reply:
            self.calls.append(("chat", call.model_name, budget, call.require_local))
            return self.reply[call.model_name]
        return super().chat(call, budget)


def test_embed_wrong_dimensions_falls_back(harness):
    class ShortVectors(FakeAdapter):
        def embed(self, call, budget):
            reply = super().embed(call, budget)
            if call.model_name == "fake.a":
                return EmbedReply(vectors=[v[:3] for v in reply.vectors], input_tokens=1)
            return reply

    rt = harness.build(adapter=ShortVectors())
    with use_runtime(rt):
        r = embed(EmbedRequest(task="proc.emb", texts=["one", "two"], level="public"))
    assert r.usage.model == "fake.b" and r.usage.fallback_used is True
    assert len(r.vectors) == 2 and all(len(v) == 8 for v in r.vectors)


def test_cost_comes_from_registry_prices(harness):
    rt = harness.build(models=_models(price_in_per_mtok=2.0, price_out_per_mtok=4.0),
                       script={"fake.a": ["reply:one two three"]})
    with use_runtime(rt):
        r = generate(gen())
    assert (r.usage.input_tokens, r.usage.output_tokens) == (1, 3)
    assert math.isclose(r.usage.cost_usd, (1 * 2.0 + 3 * 4.0) / 1_000_000, abs_tol=1e-9)
    row = rows_of(rt)[0]
    assert math.isclose(row.cost_usd, r.usage.cost_usd, abs_tol=1e-9)


def test_meter_rows_per_attempt_and_per_outcome(harness):
    rt = harness.build(script={"fake.a": ["fail:auth"], "fake.b": ["ok"]}, cache=BoundedCache(MemoryCache(), breaker_s=9))
    with use_runtime(rt):
        generate(gen())
        generate(gen())  # cached
        with pytest.raises(PolicyBlocked):
            generate(gen("proc.low", CONFIDENTIAL))
    rows = rows_of(rt)
    assert [(r.outcome, r.model, r.error_kind, r.attempt) for r in rows] == [
        ("failed", "fake.a", "auth", 1), ("ok", "fake.b", None, 1), ("cached", "fake.b", None, 1),
        ("blocked", None, None, 0)]
    assert rows[1].fallback_used is True and rows[0].task == "proc.gen" and rows[0].operation == "generate"
    assert SECRET not in json.dumps([r.model_dump() for r in rows])

    rt2 = harness.build(script={"fake.a": ["fail:auth"], "fake.b": ["fail:client"]}, subdir="r2")
    with use_runtime(rt2):
        with pytest.raises(NoModelAvailable):
            generate(gen())
    assert [(r.outcome, r.model) for r in rows_of(rt2)] == [
        ("failed", "fake.a"), ("failed", "fake.b"), ("no_model", None)]


def test_slow_meter_store_does_not_delay_the_call(harness):
    release = harness.release()

    class SlowSink(MemorySink):
        def write(self, rows):
            release.wait(3)
            super().write(rows)

    rt = harness.build(sink=SlowSink())
    with use_runtime(rt):
        started = time.monotonic()
        generate(gen())
        generate(gen())
        assert time.monotonic() - started < 0.5


def test_meter_failure_does_not_reach_the_caller(harness):
    class FailingSink(MemorySink):
        def write(self, rows):
            raise RuntimeError("store down")

    rt = harness.build(sink=FailingSink())
    with use_runtime(rt):
        assert generate(gen()).text.startswith("fake-")
    rt.meter.flush(2.0)
    assert rt.meter.stats()["lost"] >= 1


def test_list_tasks_and_list_models_come_from_the_registry(harness):
    rt = harness.build()
    with use_runtime(rt):
        assert {t.task for t in list_tasks()} == {t["task"] for t in _tasks()}
        assert {m.id for m in list_models()} == {"fake.a", "fake.b", "fake.low"}


def test_priority_class_selects_the_budget(harness):
    rt = harness.build(live_connect_s=1.5, live_read_s=7.0, background_connect_s=4.0, background_read_s=30.0)
    with use_runtime(rt):
        generate(gen("proc.gen"))
        generate(gen("proc.bgq"))
    live, background = (c[2] for c in rt.test_adapter.calls)
    assert (live.connect_s, live.read_s) == (1.5, 7.0)
    assert (background.connect_s, background.read_s) == (4.0, 30.0)


def test_require_local_reaches_the_adapter(harness):
    rt = harness.build()
    with use_runtime(rt):
        generate(gen(messages=PUBLIC))
        generate(gen(messages=[{"role": "user", "content": "x", "level": "internal"}]))
        generate(gen(messages=CONFIDENTIAL))
    assert [c[3] for c in rt.test_adapter.calls] == [False, False, True]


def _options(n):
    return [f"option-{i}" for i in range(n)]


def test_decide_with_20_options_uses_logprobs(harness):
    rec = Recorder()
    rt = harness.build(adapter=rec)
    with use_runtime(rt):
        d = decide(pick(options=_options(20)))
    call = rec.chat_calls[0]
    assert d.method == "logprobs" and call.top_logprobs == 20 and call.max_tokens == 1
    assert len(d.probabilities) == 20


def test_decide_over_20_options_uses_verbalized_on_a_logprobs_model(harness):
    rec = Recorder()
    rt = harness.build(adapter=rec)
    with use_runtime(rt):
        d = decide(pick(options=_options(21)))
    call = rec.chat_calls[0]
    assert call.model_name == "fake.a"  # the logprobs model, used verbalized for this call
    assert d.method == "verbalized" and call.top_logprobs is None and call.max_tokens == 200
    assert call.temperature == 0 and len(d.probabilities) == 21


def test_decide_uses_the_first_position_with_a_label(harness):
    reply = ChatReply(text="Hello", input_tokens=1, output_tokens=2,
                      top_logprobs=[{"Hello": -0.1, "x": -3.0}, {" b": -0.2, "A": -2.0}, {"A": -0.01}])
    rt = harness.build(adapter=Recorder(reply={"fake.a": reply}))
    with use_runtime(rt):
        d = decide(pick())
    assert d.method == "logprobs" and d.usage.model == "fake.a"
    ratio = d.probabilities[OPTIONS[1]] / d.probabilities[OPTIONS[0]]
    assert math.isclose(ratio, math.exp(1.8), rel_tol=1e-9)  # from the second position only
    assert d.probabilities[OPTIONS[2]] == 0.0 and d.choice == OPTIONS[1]


def test_decide_without_a_label_at_any_position_falls_back(harness):
    reply = ChatReply(text="Hello", input_tokens=1, output_tokens=1, top_logprobs=[{"Hello": -0.1}, {"zzz": -1.0}])
    rt = harness.build(adapter=Recorder(reply={"fake.a": reply}))
    with use_runtime(rt):
        d = decide(pick())
    assert d.usage.model == "fake.b" and d.usage.fallback_used is True and d.method == "verbalized"


def test_decide_puts_the_instruction_last(harness):
    rec = Recorder()
    rt = harness.build(adapter=rec)
    request = pick(messages=[{"role": "system", "content": "sys", "level": "public"},
                             {"role": "user", "content": "question", "level": "public"}])
    with use_runtime(rt):
        decide(request)
    messages = rec.chat_calls[0].messages
    assert [m.content for m in messages[:2]] == ["sys", "question"]
    assert messages[-1].role == "user" and messages[-1].content.startswith("Choose exactly one")
    assert all(f"[{label}] {opt}" in messages[-1].content for label, opt in zip("ABC", OPTIONS))
