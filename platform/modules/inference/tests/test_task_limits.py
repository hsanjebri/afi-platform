"""Local-only tasks, the per-task attempt limit and the request's own deadline. Fake values only."""
import pytest
from pydantic import ValidationError

from kernel.config import InferenceSettings, Settings
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.cache import BoundedCache, MemoryCache
from modules.inference.contract import DecideRequest, GenerateRequest, Message, NoModelAvailable, decide, generate
from modules.inference.gate import gate
from modules.inference.registry import RegistryError, load_registry
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, http_model, write_registry


def _task(name="proc.t", model="m1", *, priority="background", **extra):
    return {"task": name, "operation": "generate", "priority": priority, "model": model, "fallbacks": [], **extra}


def _gen(level="public", task="proc.t", **kw):
    return GenerateRequest(task=task, messages=[Message(role="user", content="x", level=level)], **kw)


def _ollama(clearance="internal"):
    return http_model("o", provider="ollama", clearance=clearance)


def _rt(tmp_path, models, tasks, *, ollama_url=None, local_hosts="", adapter=None, clock=None, sleep=None, cache=None,
        **settings_kw):
    path = write_registry(tmp_path, models, tasks)
    inf = InferenceSettings(_env_file=None, registry_file=path, allow_fake=True, cache_enabled=False, meter="off",
                            ollama_base_url=ollama_url, local_hosts=local_hosts, **settings_kw)
    kw = {k: v for k, v in (("clock", clock), ("sleep", sleep)) if v is not None}
    adapters = {"fake": adapter} if adapter else None
    return build_runtime(Settings(_env_file=None, inference=inf), adapters=adapters, cache=cache, **kw)


@pytest.mark.parametrize("level", ["public", "internal"])
def test_local_only_task_drops_a_remote_ollama(tmp_path, level):
    rt = _rt(tmp_path, [_ollama()], [_task(model="o", local_only=True)], ollama_url="https://models.example.org")
    with pytest.raises(NoModelAvailable) as info:
        gate(rt, _gen(level), "generate")
    assert "local-only" in str(info.value)
    shutdown(rt)


def test_local_only_task_keeps_a_loopback_ollama(tmp_path):
    rt = _rt(tmp_path, [_ollama()], [_task(model="o", local_only=True)], ollama_url="http://127.0.0.1:1")
    for level in ("public", "internal"):
        result = gate(rt, _gen(level), "generate")
        assert [m.id for m in result.eligible] == ["o"]
        assert result.require_local is True
    shutdown(rt)


def test_local_only_task_keeps_an_allow_listed_host_and_drops_a_remote_fallback(tmp_path):
    models = [_ollama(), http_model("far", provider="lunaroute")]
    rt = _rt(tmp_path, models, [_task(model="far", local_only=True, fallbacks=["o"])],
             ollama_url="https://models.internal.test", local_hosts="models.internal.test")
    assert [m.id for m in gate(rt, _gen(), "generate").eligible] == ["o"]
    shutdown(rt)


def test_tasks_without_the_flag_are_unchanged(tmp_path):
    rt = _rt(tmp_path, [_ollama()], [_task(model="o")], ollama_url="https://models.example.org")
    result = gate(rt, _gen("public"), "generate")
    assert [m.id for m in result.eligible] == ["o"]
    assert result.require_local is False
    shutdown(rt)


def test_registry_parses_local_only_and_max_attempts(tmp_path):
    models = [fake_model("m1")]
    reg = load_registry(write_registry(tmp_path, models, [_task(local_only=True, max_attempts=1)]), allow_fake=True)
    spec = reg.task("proc.t")
    assert spec.local_only is True and spec.max_attempts == 1
    plain = load_registry(write_registry(tmp_path, models, [_task()]), allow_fake=True).task("proc.t")
    assert plain.local_only is False and plain.max_attempts is None
    for bad in (0, 11):
        with pytest.raises(RegistryError):
            load_registry(write_registry(tmp_path, models, [_task(max_attempts=bad)]), allow_fake=True)


def test_max_attempts_overrides_the_class_policy(tmp_path):
    attempts = {}
    for name, extra in (("limited", {"max_attempts": 1}), ("default", {})):
        adapter = FakeAdapter({"m1": ["fail:server"]})
        (tmp_path / name).mkdir()
        rt = _rt(tmp_path / name, [fake_model("m1")], [_task(**extra)], adapter=adapter, sleep=lambda s: None)
        with use_runtime(rt), pytest.raises(NoModelAvailable):
            generate(_gen())
        attempts[name] = len(adapter.calls)
        shutdown(rt, timeout_s=0.5)
    assert attempts == {"limited": 1, "default": 3}


def test_request_deadline_caps_the_call(tmp_path):
    class Clock:
        t = 100.0

        def __call__(self):
            return self.t

        def sleep(self, s):
            self.t += s

    clock = Clock()
    starts = []

    class Timed(FakeAdapter):
        def chat(self, call, budget):
            starts.append(clock.t)
            return super().chat(call, budget)

    started_at = clock.t
    rt = _rt(tmp_path, [fake_model("m1")], [_task()], adapter=Timed({"m1": ["fail:server"]}), clock=clock,
             sleep=clock.sleep, background_backoff_s=1.0, background_call_s=60.0, background_attempt_s=1.0)
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(_gen(deadline_s=2.0))
    assert len(starts) == 2 and all(t < started_at + 2.0 for t in starts)
    assert clock.t <= started_at + 2.0

    clock.t = 100.0
    starts.clear()
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(_gen())  # no deadline_s: the class's three attempts
    assert len(starts) == 3
    shutdown(rt, timeout_s=0.5)


def test_request_deadline_never_extends_the_class_limit(tmp_path):
    clock_t = [0.0]

    def sleep(s):
        clock_t[0] += s

    adapter = FakeAdapter({"m1": ["fail:server"]})
    rt = _rt(tmp_path, [fake_model("m1")], [_task()], adapter=adapter, clock=lambda: clock_t[0], sleep=sleep,
             background_backoff_s=1.0, background_call_s=1.5, background_attempt_s=1.0)
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        generate(_gen(deadline_s=600))
    assert len(adapter.calls) == 2  # attempt at 0, sleep 1, attempt at 1, sleep capped to 0.5, spent
    shutdown(rt, timeout_s=0.5)


def test_deadline_is_not_in_the_cache_key(tmp_path):
    adapter = FakeAdapter()
    rt = _rt(tmp_path, [fake_model("m1")], [_task()], adapter=adapter, cache=BoundedCache(MemoryCache(), breaker_s=10))
    with use_runtime(rt):
        first = generate(_gen(deadline_s=5))
        second = generate(_gen(deadline_s=30))
        third = generate(_gen())
    assert [first.usage.cached, second.usage.cached, third.usage.cached] == [False, True, True]
    assert len(adapter.calls) == 1
    shutdown(rt, timeout_s=0.5)


def _pick(**kw):
    return DecideRequest(task="proc.d", messages=[Message(role="user", content="x", level="public")],
                         options=["a", "b"], options_level="public", **kw)


def _decide_task():
    return _task("proc.d", operation="decide")


def test_decide_deadline_caps_the_call(tmp_path):
    class Clock:
        t = 0.0

        def __call__(self):
            return self.t

        def sleep(self, s):
            self.t += s

    clock = Clock()
    starts = []

    class Timed(FakeAdapter):
        def chat(self, call, budget):
            starts.append(clock.t)
            return super().chat(call, budget)

    started_at = clock.t
    rt = _rt(tmp_path, [fake_model("m1")], [_decide_task()], adapter=Timed({"m1": ["fail:server"]}), clock=clock,
             sleep=clock.sleep, background_backoff_s=1.0, background_call_s=60.0, background_attempt_s=1.0)
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        decide(_pick(deadline_s=2.0))
    assert len(starts) == 2 and all(t < started_at + 2.0 for t in starts)
    assert clock.t <= started_at + 2.0

    clock.t = 100.0
    starts.clear()
    with use_runtime(rt), pytest.raises(NoModelAvailable):
        decide(_pick())  # no deadline_s: the class's three attempts
    assert len(starts) == 3
    shutdown(rt, timeout_s=0.5)


def test_decide_deadline_bounds():
    for bad in (0, 601):
        with pytest.raises(ValidationError):
            _pick(deadline_s=bad)
    assert _pick(deadline_s=600).deadline_s == 600


def test_decide_deadline_not_in_cache_key(tmp_path):
    adapter = FakeAdapter()
    rt = _rt(tmp_path, [fake_model("m1")], [_decide_task()], adapter=adapter,
             cache=BoundedCache(MemoryCache(), breaker_s=10))
    with use_runtime(rt):
        first = decide(_pick(deadline_s=5.0))
        second = decide(_pick(deadline_s=30.0))
    assert [first.usage.cached, second.usage.cached] == [False, True]
    assert len(adapter.calls) == 1
    shutdown(rt, timeout_s=0.5)
