"""Replay goes through the ordinary gate with a lossless meter; reports hold numbers and codes only."""
import pytest

from kernel.config import InferenceSettings, Settings, get_settings
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.contract import DecideRequest, GenerateRequest, recordings, replay
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.replay import ListMeter, candidate_runtime
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.guards_double import MemoryGuards
from modules.inference.tests.helpers import fake_model, http_model, write_registry
from modules.inference.tests.netaudit import NetworkAudit

PROMPT = "PROMPT-SECRET-31 about the delay"
OPTIONS = ["alpha-option", "beta-option"]


def messages(level="internal"):
    return [{"role": "user", "content": PROMPT, "level": level}]


def task(name, operation, model, fallbacks=()):
    return {"task": name, "operation": operation, "priority": "live", "model": model, "fallbacks": list(fallbacks)}


@pytest.fixture
def world(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    monkeypatch.setenv("INFERENCE_REPLAY_REPORTS_DIR", str(reports))
    get_settings.cache_clear()
    made = []

    class World:
        def __init__(self):
            self.fake = FakeAdapter()
            self.luna = FakeAdapter()
            self.models = [fake_model("fake.a"), fake_model("fake.b"), http_model("luna.chat"),
                           http_model("anth.chat", provider="anthropic")]
            self.n = 0

        def registry(self, tasks, models=None):
            self.n += 1
            directory = tmp_path / f"reg{self.n}"
            directory.mkdir()
            return write_registry(directory, models or self.models, tasks)

        def runtime(self, path):
            settings = Settings(_env_file=None, inference=InferenceSettings(
                _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
                recording_store="memory", live_backoff_s=0.01, lunaroute_base_url="https://luna.example.invalid"))
            rt = build_runtime(settings, adapters={"fake": self.fake, "lunaroute": self.luna},
                               meter=AsyncMeter(MemorySink(), flush_interval_s=0.05), guards=MemoryGuards())
            made.append(rt)
            return rt

        def record(self, rt, level="internal", *, gen=1, pick=0):
            with use_runtime(rt):
                from modules.inference.contract import decide, generate
                for _ in range(gen):
                    generate(GenerateRequest(task="proc.gen", messages=messages(level)))
                for _ in range(pick):
                    decide(DecideRequest(task="proc.pick", messages=messages(level), options=OPTIONS,
                                         options_level=level))
                assert rt.recorder.flush(5)

    yield World()
    for rt in made:
        shutdown(rt, timeout_s=0.5)
    get_settings.cache_clear()


BASE_TASKS = [task("proc.gen", "generate", "fake.a"), task("proc.pick", "decide", "fake.a")]


def test_replay_uses_candidate_registry(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt, gen=2, pick=1)
    candidate = world.registry([task("proc.gen", "generate", "fake.b"), task("proc.pick", "decide", "fake.b")])
    before = len(world.fake.calls)
    with use_runtime(rt):
        report = replay(registry_path=candidate)
    replayed = [c[1] for c in world.fake.calls[before:]]
    assert replayed == ["fake.b"] * 3 and report.recordings == 3 and len(report.rows) == 3
    from modules.inference.reports import registry_sha256
    assert report.candidate_registry_sha256 == registry_sha256(candidate) and report.seq == 1
    assert all(row.error_kind is None and row.tokens > 0 for row in report.rows)


def test_confidential_recording_never_reaches_external_model(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt, level="confidential")
    candidate = world.registry([task("proc.gen", "generate", "luna.chat")])  # an external destination, internal
    with use_runtime(rt), NetworkAudit() as audit:
        report = replay(registry_path=candidate)
    audit.assert_no_network()
    assert world.luna.calls == []
    assert [row.error_kind for row in report.rows] == ["PolicyBlocked"]


def test_blocked_row_carries_no_text(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt, level="confidential")
    with use_runtime(rt):
        report = replay(registry_path=world.registry([task("proc.gen", "generate", "luna.chat")]))
    blob = report.model_dump_json()
    assert "PROMPT-SECRET" not in blob and "luna" not in blob and "PolicyBlocked" in blob


def test_replay_meter_keeps_every_row(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    meter = ListMeter()
    candidate = candidate_runtime(rt, world.registry(BASE_TASKS), meter)
    try:
        assert candidate.meter is meter and type(candidate.meter).__name__ == "ListMeter"
        assert candidate.settings.cache_enabled is False and candidate.settings.recording_enabled is False
        from modules.inference.meter import MeterRow
        for index in range(25_000):  # more than the async meter's queue holds: nothing may be dropped
            meter.record(MeterRow(trace_id="t" * 32, task="proc.gen", operation="generate", priority="live",
                                  data_level="internal", outcome="ok", attempt=index))
        assert meter.count() == 25_000 and meter.stats()["dropped"] == 0
    finally:
        for runner in (candidate.guard_runner, candidate.scan_runner):
            runner.close()


def _failing_chain(world, first_error_model, fallback):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt)
    return rt, world.registry([task("proc.gen", "generate", first_error_model, [fallback])])


def test_billed_timeout_counts_as_spend_unknown(world):
    world.fake = FakeAdapter({"fake.a": ["ok", "fail:timeout"]})
    rt, candidate = _failing_chain(world, "fake.a", "fake.b")
    with use_runtime(rt):
        report = replay(registry_path=candidate)
    failed_calls = len([c for c in world.fake.calls if c[1] == "fake.a"]) - 1  # the first call was the recording
    assert failed_calls >= 1
    (row,) = report.rows
    assert row.spend_unknown == failed_calls and row.error_kind is None  # served by the fallback


def test_not_configured_attempt_is_not_spend_unknown(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt)
    candidate = world.registry([task("proc.gen", "generate", "anth.chat", ["fake.b"])])  # no anthropic adapter
    with use_runtime(rt):
        report = replay(registry_path=candidate)
    (row,) = report.rows
    assert row.spend_unknown == 0 and row.error_kind is None and row.tokens > 0


def test_replay_unknown_id_returns_empty_rows(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt)
    with use_runtime(rt):
        report = replay(ids=[9999])
    assert report.rows == [] and report.recordings == 0


def test_replay_selects_ids_and_limit(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt, gen=3)
    with use_runtime(rt):
        newest = sorted(r.id for r in recordings())
        assert replay(ids=[newest[0]]).recordings == 1
        assert replay(limit=2).recordings == 2
        assert replay().recordings == 3


def test_replay_does_not_record_again(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt, gen=2)
    with use_runtime(rt):
        replay()
        assert rt.recorder.flush(5)
        assert len(recordings()) == 2 and rt.recorder.stats().queued == 2


def test_replay_empty_selection_reads_nothing(world):
    rt = world.runtime(world.registry(BASE_TASKS))
    world.record(rt)
    with use_runtime(rt):
        report = replay(ids=[])
    assert report.rows == [] and report.recordings == 0
