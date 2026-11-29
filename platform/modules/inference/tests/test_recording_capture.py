"""Capture in the call path: what is recorded, where, and that recording never changes a call."""
import pytest

from kernel.config import InferenceSettings, Settings
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.cache import BoundedCache, MemoryCache
from modules.inference.contract import (
    DecideRequest,
    GenerateRequest,
    KnownValues,
    decide,
    generate,
    recording_stats,
    recordings,
    stream,
)
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.guards_double import MemoryGuards
from modules.inference.tests.helpers import fake_model, http_model, write_registry

BIDDER = "Societe Fictive Omega"
PROMPT = "What is the delay for this tender"
OPTIONS = ["alpha-option", "beta-option", "gamma-option"]
INTERNAL = [{"role": "user", "content": PROMPT, "level": "internal"}]


def tasks():
    return [
        {"task": "proc.gen", "operation": "generate", "priority": "live", "model": "fake.a"},
        {"task": "proc.pick", "operation": "decide", "priority": "live", "model": "fake.a"},
        {"task": "proc.pseudo", "operation": "generate", "priority": "live", "model": "luna.chat",
         "pseudonymise": True},
    ]


@pytest.fixture
def build(tmp_path):
    made = []

    def make(*, script=None, cache=None, recorder=None, **settings_kw):
        path = write_registry(tmp_path, [fake_model("fake.a"), http_model("luna.chat")], tasks())
        settings_kw.setdefault("recording_store", "memory")
        settings = Settings(_env_file=None, inference=InferenceSettings(
            _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
            lunaroute_base_url="https://luna.example.invalid", **settings_kw))
        adapter = FakeAdapter(script)
        sink = MemorySink()
        rt = build_runtime(settings, adapters={"fake": adapter, "lunaroute": adapter}, cache=cache,
                           meter=AsyncMeter(sink, flush_interval_s=0.05), guards=MemoryGuards(), recorder=recorder)
        rt.test_sink = sink
        made.append(rt)
        return rt

    yield make
    for rt in made:
        shutdown(rt, timeout_s=0.5)


def stored(rt):
    assert rt.recorder.flush(5)
    return recordings()


def test_generate_is_recorded(build):
    rt = build()
    with use_runtime(rt):
        result = generate(GenerateRequest(task="proc.gen", messages=INTERNAL, max_tokens=77))
        (row,) = stored(rt)
    assert (row.task, row.operation, row.model, row.level) == ("proc.gen", "generate", "fake.a", "internal")
    assert [m.content for m in row.request] == [PROMPT] and row.max_tokens == 77
    assert row.reply == result.text and row.reply.startswith("fake-")
    assert row.usage.trace_id == result.usage.trace_id and row.usage.input_tokens == 1


def test_decide_is_recorded_with_options(build):
    rt = build()
    with use_runtime(rt):
        result = decide(DecideRequest(task="proc.pick", messages=INTERNAL, options=OPTIONS,
                                      options_level="internal"))
        (row,) = stored(rt)
    assert row.operation == "decide" and row.options == OPTIONS and row.reply == result.choice
    assert row.reply in OPTIONS


def test_stream_is_recorded_after_last_chunk(build):
    rt = build(script={"fake.a": ["reply:streamed words go here"]})
    with use_runtime(rt):
        chunks = list(stream(GenerateRequest(task="proc.gen", messages=INTERNAL)))
        (row,) = stored(rt)
    text = "".join(c.text for c in chunks)
    assert text == "streamed words go here" and row.reply == text and row.operation == "stream"
    assert row.usage.output_tokens == 3


def test_stream_early_close_records_partial_call(build):
    rt = build(script={"fake.a": ["reply:streamed words go here"]})
    with use_runtime(rt):
        it = stream(GenerateRequest(task="proc.gen", messages=INTERNAL))
        first = next(it)
        it.close()
        it.close()  # idempotent: one row
        (row,) = stored(rt)
    assert row.reply == first.text and row.reply != "streamed words go here" and row.usage.output_tokens == 0


def test_cache_hit_is_not_recorded(build):
    rt = build(cache=BoundedCache(MemoryCache(), breaker_s=10))
    with use_runtime(rt):
        first = generate(GenerateRequest(task="proc.gen", messages=INTERNAL))
        second = generate(GenerateRequest(task="proc.gen", messages=INTERNAL))
        rows = stored(rt)
    assert second.usage.cached is True and first.usage.cached is False
    assert len(rows) == 1 and rows[0].usage.trace_id == first.usage.trace_id


def test_recorded_reply_is_pre_restore_and_contains_no_original_name(build):
    rt = build(script={"luna.chat": ["reply:[BIDDER_A] wins the lot"]})
    request = GenerateRequest(
        task="proc.pseudo", known=KnownValues(bidders=[BIDDER]),
        messages=[{"role": "user", "content": f"Who wins, {BIDDER}?", "level": "internal"}])
    with use_runtime(rt):
        result = generate(request)
        (row,) = stored(rt)
    assert BIDDER in result.text  # the caller gets the restored text
    assert row.reply == "[BIDDER_A] wins the lot" and BIDDER not in row.reply
    assert BIDDER not in " ".join(m.content for m in row.request)


def test_recorded_request_contains_no_bidder_name(build):
    rt = build()
    request = GenerateRequest(task="proc.gen", known=KnownValues(bidders=[BIDDER]),
                              messages=[{"role": "user", "content": f"Offer of {BIDDER} is late", "level": "internal"}])
    with use_runtime(rt):
        generate(request)
        (row,) = stored(rt)
    assert BIDDER not in row.request[0].content and "late" in row.request[0].content


def test_recording_disabled_records_nothing(build):
    rt = build(recording_enabled=False)
    with use_runtime(rt):
        generate(GenerateRequest(task="proc.gen", messages=INTERNAL))
        assert stored(rt) == [] and recording_stats().queued == 0


class ExplodingRecorder:
    def record(self, capture):
        raise RuntimeError("recorder down")

    def stats(self):
        raise RuntimeError

    def flush(self, timeout_s=0):
        return True

    def close(self, timeout_s=0):
        return None


def test_recorder_failure_does_not_fail_the_call(build):
    rt = build(recorder=ExplodingRecorder())
    with use_runtime(rt):
        result = generate(GenerateRequest(task="proc.gen", messages=INTERNAL))
    assert result.text.startswith("fake-")


def test_recording_does_not_add_a_meter_row(build):
    counts = {}
    for enabled in (True, False):
        rt = build(recording_enabled=enabled)
        with use_runtime(rt):
            generate(GenerateRequest(task="proc.gen", messages=INTERNAL))
            stored(rt)
        rt.meter.flush(2.0)
        counts[enabled] = len(rt.test_sink.rows)
    assert counts == {True: 1, False: 1}
