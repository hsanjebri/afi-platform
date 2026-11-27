"""Stream tests over the in-process FakeAdapter and scripted providers. Fake values only."""
import itertools

import pytest

from kernel.config import InferenceSettings, Settings
from modules.inference.adapters.base import ProviderError, StreamEvent
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.cache import BoundedCache, MemoryCache
from modules.inference.contract import (
    GenerateRequest,
    NoModelAvailable,
    OperationMismatch,
    PolicyBlocked,
    StreamInterrupted,
    UnknownTask,
    stream,
)
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry

SECRET = "SECRET-PROMPT-TEXT-42"
PUBLIC = [{"role": "user", "content": SECRET, "level": "public"}]
CONFIDENTIAL = [{"role": "user", "content": SECRET, "level": "confidential"}]

TASKS = [
    {"task": "proc.gen", "operation": "generate", "priority": "live", "model": "fake.a", "fallbacks": ["fake.b"]},
    {"task": "proc.pick", "operation": "decide", "priority": "live", "model": "fake.a"},
    {"task": "proc.low", "operation": "generate", "priority": "live", "model": "fake.low"},
]


@pytest.fixture
def make(tmp_path):
    built = []

    def _make(adapter=None, script=None, cache=None, **settings_kw):
        path = write_registry(tmp_path, [fake_model("fake.a"), fake_model("fake.b"),
                                         fake_model("fake.low", clearance="internal")], TASKS)
        settings_kw.setdefault("live_backoff_s", 0.01)
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False, **settings_kw))
        adapter = adapter or FakeAdapter(script)
        sink = MemorySink()
        rt = build_runtime(settings, adapters={"fake": adapter}, cache=cache,
                           meter=AsyncMeter(sink, flush_interval_s=0.05))
        rt.test_sink, rt.test_adapter = sink, adapter
        built.append(rt)
        return rt

    yield _make
    for rt in built:
        shutdown(rt, timeout_s=0.5)


def req(task="proc.gen", messages=PUBLIC):
    return GenerateRequest(task=task, messages=messages)


class Scripted(FakeAdapter):
    """A provider whose stream yields the given events, then ends or raises."""

    def __init__(self, events, then=None):
        super().__init__()
        self.events, self.then = events, then
        self.closed = False
        self.deadlines = []

    def chat_stream(self, call, budget, *, stream_deadline):
        self.calls.append(("chat_stream", call.model_name, budget, call.require_local))
        self.deadlines.append((budget.deadline, stream_deadline))
        try:
            for event in self.events:
                yield event
            if self.then is not None:
                raise self.then
        finally:
            self.closed = True


def test_stream_raises_on_the_call_itself(make):
    rt = make(script={"fake.a": ["fail:auth"], "fake.b": ["fail:client"]})
    with use_runtime(rt):
        with pytest.raises(UnknownTask):
            stream(req("proc.nothing"))
        with pytest.raises(OperationMismatch):
            stream(req("proc.pick"))
        with pytest.raises(PolicyBlocked):
            stream(req("proc.low", CONFIDENTIAL))
        with pytest.raises(NoModelAvailable) as caught:
            stream(req())  # nothing is iterated: the error is on the call
    assert SECRET not in str(caught.value)


def test_stream_chunks_then_usage_on_last_chunk(make):
    inner = MemoryCache()
    rt = make(cache=BoundedCache(inner, breaker_s=5))
    with use_runtime(rt):
        chunks = list(stream(req()))
    assert [c.index for c in chunks] == list(range(len(chunks)))
    assert all(c.task == "proc.gen" for c in chunks)
    assert chunks[-1].done is True and chunks[-1].usage is not None
    assert all(not c.done and c.usage is None for c in chunks[:-1])
    assert "".join(c.text for c in chunks).startswith("fake-")
    u = chunks[-1].usage
    assert (u.provider, u.model, u.fallback_used, u.cached) == ("fake", "fake.a", False, False)
    assert (u.input_tokens, u.output_tokens) == (1, 3)
    assert inner.gets == 0 and inner.sets == 0  # a stream is never cached
    rt.meter.flush(2.0)
    assert [(r.operation, r.outcome, r.model) for r in rt.test_sink.rows] == [("stream", "ok", "fake.a")]


def test_stream_falls_back_before_first_chunk(make):
    rt = make(script={"fake.a": ["fail:server"]})
    with use_runtime(rt):
        chunks = list(stream(req()))
    assert chunks[-1].usage.model == "fake.b" and chunks[-1].usage.fallback_used is True
    rt.meter.flush(2.0)
    rows = rt.test_sink.rows
    assert [(r.outcome, r.model, r.error_kind) for r in rows] == [
        ("failed", "fake.a", "server"), ("failed", "fake.a", "server"), ("ok", "fake.b", None)]


def test_stream_failure_after_first_chunk_is_interrupted(make):
    provider = Scripted([StreamEvent(text="first part")], then=ProviderError("timeout"))
    rt = make(adapter=provider)
    with use_runtime(rt):
        it = stream(req())
        assert next(it).text == "first part"
        with pytest.raises(StreamInterrupted) as caught:
            next(it)
        assert list(it) == []  # finished
    text = str(caught.value)
    assert "proc.gen" in text and "timeout" in text and "first part" not in text and SECRET not in text
    assert provider.closed is True
    rt.meter.flush(2.0)
    assert [(r.outcome, r.error_kind) for r in rt.test_sink.rows] == [("interrupted", "timeout")]


def test_stream_ending_without_done_after_first_chunk_is_interrupted(make):
    provider = Scripted([StreamEvent(text="only part")])
    rt = make(adapter=provider)
    with use_runtime(rt):
        it = stream(req())
        assert next(it).text == "only part"
        with pytest.raises(StreamInterrupted):
            next(it)
    rt.meter.flush(2.0)
    assert [(r.outcome, r.error_kind) for r in rt.test_sink.rows] == [("interrupted", "invalid_response")]


def test_early_close_records_the_call(make):
    provider = Scripted([StreamEvent(text="one"), StreamEvent(text="two"), StreamEvent(done=True)])
    rt = make(adapter=provider)
    with use_runtime(rt):
        it = stream(req())
        assert next(it).text == "one"
        it.close()
        it.close()  # idempotent
        assert list(it) == []
    assert provider.closed is True
    rt.meter.flush(2.0)
    rows = rt.test_sink.rows
    assert [(r.operation, r.outcome, r.model) for r in rows] == [("stream", "ok", "fake.a")]


def test_stream_gets_the_whole_call_deadline(make):
    provider = Scripted([StreamEvent(text="x"), StreamEvent(done=True)])
    rt = make(adapter=provider, live_call_s=60, live_attempt_s=25)
    with use_runtime(rt):
        list(stream(req()))
    attempt_deadline, stream_deadline = provider.deadlines[0]
    assert abs((stream_deadline - attempt_deadline) - 35.0) < 0.5


class ClosableStream:
    """A provider stream that is not a generator: `closed` is set only by an explicit `close()` call."""

    def __init__(self, events):
        self._events = iter(events)
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        return next(self._events)

    def close(self):
        self.closed = True


class ClosableProvider(FakeAdapter):
    def __init__(self, events):
        super().__init__()
        self.source = ClosableStream(events)

    def chat_stream(self, call, budget, *, stream_deadline):
        return self.source


def test_stream_past_the_deadline_is_interrupted_by_the_iterator(make):
    provider = ClosableProvider(StreamEvent(text="more") for _ in itertools.count())  # never ends by itself
    rt = make(adapter=provider, live_call_s=5, live_attempt_s=5)
    offset = [0.0]
    base = rt.clock
    rt.clock = lambda: base() + offset[0]
    with use_runtime(rt):
        it = stream(req())
        assert next(it).text == "more"
        offset[0] = 100.0  # past the whole-call deadline; the provider could still deliver
        with pytest.raises(StreamInterrupted) as caught:
            next(it)
        assert "deadline" in str(caught.value)
        assert list(it) == []
    rt.meter.flush(2.0)
    assert [(r.outcome, r.error_kind) for r in rt.test_sink.rows] == [("interrupted", "deadline")]


def test_stream_closes_the_provider_stream_on_interrupt(make):
    provider = ClosableProvider([StreamEvent(text="first part")])  # ends without done: an interruption
    rt = make(adapter=provider)
    with use_runtime(rt):
        it = stream(req())
        assert next(it).text == "first part"
        assert provider.source.closed is False
        with pytest.raises(StreamInterrupted):
            next(it)
    assert provider.source.closed is True
