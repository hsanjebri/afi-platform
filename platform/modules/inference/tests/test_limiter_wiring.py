"""The limiter inside the call path: busy falls through, meter rows, slot lifetime, every operation (#23).

Over the in-process FakeAdapter and scripted providers. Fake values only."""
import threading

import pytest

from kernel.config import InferenceSettings, Settings
from modules.inference.adapters.base import ProviderError, StreamEvent
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.contract import (
    DecideRequest,
    EmbedRequest,
    GenerateRequest,
    NoModelAvailable,
    ReadImageRequest,
    SpeakRequest,
    TranscribeRequest,
    decide,
    embed,
    generate,
    read_image,
    speak,
    stream,
    transcribe,
)
from modules.inference.limiter import MemoryLimiter
from modules.inference.meter import AsyncMeter, MemorySink, totals_of
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
MODELS = [
    fake_model("fake.a", max_concurrent=2, live_reserve=1),
    fake_model("fake.b"),
    fake_model("fake.v", clearance="public", operations=("read_image",), decide_mode=None,
               dimensions=None, max_concurrent=1, live_reserve=0),
    {"id": "azure.stt", "provider": "azure", "name": "stt", "clearance": "internal", "operations": ["transcribe"],
     "max_concurrent": 1, "live_reserve": 0},
    {"id": "azure.tts", "provider": "azure", "name": "tts", "clearance": "internal", "operations": ["speak"],
     "max_concurrent": 1, "live_reserve": 0},
    fake_model("fake.e", operations=("embed",), decide_mode=None, max_concurrent=1, live_reserve=0),
]
TASKS = [
    {"task": "proc.live", "operation": "generate", "priority": "live", "model": "fake.a", "fallbacks": ["fake.b"]},
    {"task": "proc.night", "operation": "generate", "priority": "background", "model": "fake.a",
     "fallbacks": ["fake.b"]},
    {"task": "proc.only_a", "operation": "generate", "priority": "live", "model": "fake.a"},
    {"task": "proc.stream", "operation": "stream", "priority": "live", "model": "fake.a", "fallbacks": ["fake.b"]},
    {"task": "proc.pick", "operation": "decide", "priority": "live", "model": "fake.a"},
    {"task": "proc.embed", "operation": "embed", "priority": "live", "model": "fake.e"},
    {"task": "voice.stt", "operation": "transcribe", "priority": "live", "model": "azure.stt"},
    {"task": "voice.tts", "operation": "speak", "priority": "live", "model": "azure.tts"},
    {"task": "ocr.page", "operation": "read_image", "priority": "live", "model": "fake.v"},
]
MSG = [{"role": "user", "content": "bonjour", "level": "public"}]


class SpyLimiter(MemoryLimiter):
    def __init__(self):
        super().__init__()
        self.asked = []

    def acquire(self, model, priority, deadline_s, hold_s=None):
        self.asked.append((model.id, priority))
        return super().acquire(model, priority, deadline_s, hold_s)


@pytest.fixture
def make(tmp_path):
    built = []

    def _make(adapter=None, sleep=None, **settings_kw):
        path = write_registry(tmp_path, MODELS, TASKS)
        settings_kw.setdefault("live_backoff_s", 0.01)
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False, **settings_kw))
        sink, limiter = MemorySink(), SpyLimiter()
        adapter = adapter or FakeAdapter()
        kw = {"sleep": sleep} if sleep else {}
        rt = build_runtime(settings, adapters={"fake": adapter, "azure": adapter}, meter=AsyncMeter(sink, flush_interval_s=0.05),
                           limiter=limiter, **kw)
        rt.sink, rt.adapter = sink, adapter
        built.append(rt)
        return rt

    yield _make
    for rt in built:
        shutdown(rt, timeout_s=0.5)


def _entry(rt, model_id):
    return next(m for t in ("proc.live", "proc.embed", "ocr.page", "voice.stt", "voice.tts")
                for m in rt.registry.chain(t) if m.id == model_id)


def _fill(rt, model_id, priority, n):
    entry = _entry(rt, model_id)
    return [rt.limiter.acquire(entry, priority, 1.0) for _ in range(n)]


def _rows(rt):
    rt.meter.flush(2.0)
    return rt.sink.rows


def gen(task="proc.live"):
    return GenerateRequest(task=task, messages=MSG)


def test_a_busy_model_falls_to_the_next_model(make):
    rt = make()
    with use_runtime(rt):
        held = _fill(rt, "fake.a", "live", 2)                # fake.a is at its cap
        result = generate(gen())
    assert all(h is not None for h in held)
    assert result.usage.model == "fake.b" and result.usage.fallback_used is True
    assert [c[1] for c in rt.adapter.calls] == ["fake.b"]    # fake.a was never called


def test_busy_writes_a_row_with_no_tokens_no_cost_and_is_not_a_failure(make):
    rt = make()
    with use_runtime(rt):
        _fill(rt, "fake.a", "live", 2)
        generate(gen())
    rows = _rows(rt)
    busy = [r for r in rows if r.outcome == "busy"]
    assert len(busy) == 1
    row = busy[0]
    assert (row.model, row.attempt, row.input_tokens, row.output_tokens, row.cost_usd) == ("fake.a", 0, 0, 0, 0.0)
    assert row.error_kind == "busy"
    by_model = {t.model: t for t in totals_of(rows)}
    assert by_model["fake.a"].failures == 0 and by_model["fake.a"].busy == 1
    assert [r.outcome for r in rows if r.model == "fake.b"] == ["ok"]


def test_every_model_busy_is_no_model_available_with_no_cost(make):
    rt = make()
    with use_runtime(rt):
        _fill(rt, "fake.a", "live", 2)
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_a"))
    rows = _rows(rt)
    assert sorted(r.outcome for r in rows) == ["busy", "no_model"]
    assert all(r.cost_usd == 0.0 and r.input_tokens == 0 for r in rows)
    assert rt.adapter.calls == []


def test_a_night_call_is_refused_while_the_live_place_is_reserved(make):
    rt = make()
    with use_runtime(rt):
        _fill(rt, "fake.a", "background", 1)                 # cap 2, reserve 1: background limit is 1
        night = generate(gen("proc.night"))
        live = generate(gen("proc.live"))
    assert night.usage.model == "fake.b"                     # the night call never took the reserved place
    assert live.usage.model == "fake.a"                      # the live call still found it


def test_a_night_call_is_served_while_below_its_limit(make):
    rt = make()
    with use_runtime(rt):
        assert generate(gen("proc.night")).usage.model == "fake.a"
        assert rt.limiter.held("fake.a") == 0                # released after the call


def test_the_slot_is_not_held_during_the_backoff_sleep(make):
    seen = []
    rt = make(adapter=FakeAdapter({"fake.a": ["fail:server", "ok"]}), sleep=lambda s: seen.append(
        rt_holder[0].limiter.held("fake.a")))
    rt_holder = [rt]
    with use_runtime(rt):
        result = generate(gen("proc.only_a"))
    assert result.usage.model == "fake.a"
    assert seen == [0]                                       # one backoff, and nothing was held during it


def test_an_adapter_exception_releases_the_slot(make):
    rt = make(adapter=FakeAdapter({"fake.a": ["fail:auth"]}))
    with use_runtime(rt):
        assert generate(gen()).usage.model == "fake.b"
    assert rt.limiter.held("fake.a") == 0


def test_decide_goes_through_the_limiter(make):
    rt = make()
    with use_runtime(rt):
        decide(DecideRequest(task="proc.pick", messages=MSG, options=["x", "y"], options_level="public"))
    assert ("fake.a", "live") in rt.limiter.asked


def test_embed_transcribe_speak_read_image_all_pass_through_the_limiter(make):
    rt = make()
    with use_runtime(rt):
        embed(EmbedRequest(task="proc.embed", texts=["a"], level="public"))
        transcribe(TranscribeRequest(task="voice.stt", audio=b"RIFF" + b"\x00" * 40, mime_type="audio/wav",
                                     level="public"))
        speak(SpeakRequest(task="voice.tts", text="bonjour", language="fr-FR", voice="fr-FR-FakeNeural",
                           level="public"))
        read_image(ReadImageRequest(task="ocr.page", image=PNG, mime_type="image/png", languages=("fra",),
                                    level="public"))
    assert rt.limiter.asked == [("fake.e", "live"), ("azure.stt", "live"), ("azure.tts", "live"),
                                ("fake.v", "live")]
    assert all(rt.limiter.held(m) == 0 for m in ("fake.e", "azure.stt", "azure.tts", "fake.v"))


def test_a_capped_model_refuses_every_operation_when_full(make):
    rt = make()
    with use_runtime(rt):
        _fill(rt, "fake.v", "live", 1)
        _fill(rt, "azure.stt", "live", 1)
        with pytest.raises(NoModelAvailable):
            read_image(ReadImageRequest(task="ocr.page", image=PNG, mime_type="image/png", languages=("fra",),
                                        level="public"))
        with pytest.raises(NoModelAvailable):
            transcribe(TranscribeRequest(task="voice.stt", audio=b"RIFF" + b"\x00" * 40, mime_type="audio/wav",
                                         level="public"))
    assert rt.adapter.calls == []


def test_concurrent_calls_never_exceed_the_cap(make):
    gate, inside, peak, lock = threading.Event(), [], [0], threading.Lock()

    class Gated(FakeAdapter):
        def chat(self, call, budget):
            with lock:
                inside.append(1)
                peak[0] = max(peak[0], len(inside))
            gate.wait(2)
            with lock:
                inside.pop()
            return super().chat(call, budget)

    rt = make(adapter=Gated())
    results = []
    with use_runtime(rt):
        threads = [threading.Thread(target=lambda: results.append(generate(gen("proc.only_a")).usage.model))
                   for _ in range(2)]
        [t.start() for t in threads]
        while rt.limiter.held("fake.a") < 2:
            pass
        with pytest.raises(NoModelAvailable):
            generate(gen("proc.only_a"))                     # a third live call finds the cap reached
        gate.set()
        [t.join() for t in threads]
    assert peak[0] == 2 and results == ["fake.a", "fake.a"]


# -- stream --------------------------------------------------------------------------------------


class Scripted(FakeAdapter):
    """A provider whose stream yields the given events, then ends or raises."""

    def __init__(self, events, then=None, first_error=None):
        super().__init__()
        self.events, self.then, self.first_error = events, then, first_error

    def chat_stream(self, call, budget, *, stream_deadline):
        if self.first_error is not None and call.model_name == "fake.a":
            raise self.first_error
        if call.model_name == "fake.a":
            for event in self.events:
                yield event
            if self.then is not None:
                raise self.then
        else:
            yield from super().chat_stream(call, budget, stream_deadline=stream_deadline)


def _sreq():
    return GenerateRequest(task="proc.stream", messages=MSG)


def test_stream_holds_the_slot_until_close(make):
    rt = make()
    with use_runtime(rt):
        s = stream(_sreq())
        assert rt.limiter.held("fake.a") == 1
        next(s)
        assert rt.limiter.held("fake.a") == 1
        s.close()
        assert rt.limiter.held("fake.a") == 0
        s.close()
        assert rt.limiter.held("fake.a") == 0                # a second close frees nothing more


def test_stream_releases_when_it_is_exhausted(make):
    rt = make()
    with use_runtime(rt):
        s = stream(_sreq())
        chunks = list(s)
    assert chunks[-1].done and rt.limiter.held("fake.a") == 0


def test_stream_releases_on_interruption(make):
    rt = make(adapter=Scripted([StreamEvent(text="a"), StreamEvent(text="b")], then=ProviderError("server")))
    with use_runtime(rt):
        s = stream(_sreq())
        assert rt.limiter.held("fake.a") == 1
        with pytest.raises(Exception, match="interrupted"):
            list(s)
    assert rt.limiter.held("fake.a") == 0


def test_stream_first_event_failure_releases_and_falls_back(make):
    rt = make(adapter=Scripted([], first_error=ProviderError("auth")))
    with use_runtime(rt):
        s = stream(_sreq())
        assert rt.limiter.held("fake.a") == 0                # released at once; fake.b serves
        assert rt.limiter.held("fake.b") == 0                # fake.b has no cap: nothing counted
        assert [c.text for c in s][-1] == ""
    assert rt.limiter.held("fake.a") == 0


def test_stream_busy_model_falls_to_the_next_without_holding(make):
    rt = make()
    with use_runtime(rt):
        _fill(rt, "fake.a", "live", 2)
        s = stream(_sreq())
        list(s)
    rows = _rows(rt)
    assert [r.outcome for r in rows if r.model == "fake.a"] == ["busy"]
    assert rt.limiter.held("fake.a") == 2                    # only the two test leases remain


def test_a_dropped_stream_gives_its_place_back(make):
    rt = make()
    with use_runtime(rt):
        s = stream(_sreq())
        assert rt.limiter.held("fake.a") == 1
        del s
        assert rt.limiter.held("fake.a") == 0
