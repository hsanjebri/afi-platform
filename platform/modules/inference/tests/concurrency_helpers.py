"""Fixtures for the backend concurrency tests: a blocking adapter double and a runtime builder.

`GateAdapter` blocks a call whose last message starts with `hold:` until the test sets that tag's gate. A
holding call watches `budget.abort` (when `honors_abort`) and `budget.deadline`, exactly what the real HTTP
client does, so a test can prove that a background call is taken back for a live one. Fake values only.
"""
import threading
import time
from collections import defaultdict

from kernel.config import InferenceSettings, Settings
from modules.inference.adapters.base import Budget, ChatCall, ChatReply, ProviderError
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.backend_limiter import Limiters
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import build_runtime
from modules.inference.tests.helpers import fake_model, write_registry

T = 5.0
HOLD = "hold:"

MODELS = [
    fake_model("fake.a", operations=("generate", "stream", "decide", "embed")),
    {"id": "ollama.b", "provider": "ollama", "name": "ollama-b", "clearance": "internal",
     "operations": ["generate"], "decide_mode": "logprobs"},
    {"id": "azure.stt", "provider": "azure", "name": "stt-name", "clearance": "internal",
     "operations": ["transcribe"], "enabled": True},
    {"id": "azure.tts", "provider": "azure", "name": "tts-name", "clearance": "internal",
     "operations": ["speak"], "enabled": True},
]
TASKS = [
    {"task": "proc.live", "operation": "generate", "priority": "live", "model": "fake.a"},
    {"task": "proc.live_fb", "operation": "generate", "priority": "live", "model": "fake.a",
     "fallbacks": ["ollama.b"]},
    {"task": "proc.bg", "operation": "generate", "priority": "background", "model": "fake.a"},
    {"task": "proc.pick", "operation": "decide", "priority": "live", "model": "fake.a"},
    {"task": "proc.vec", "operation": "embed", "priority": "live", "model": "fake.a"},
    {"task": "voice.transcribe", "operation": "transcribe", "priority": "live", "model": "azure.stt"},
    {"task": "voice.speak", "operation": "speak", "priority": "live", "model": "azure.tts"},
]


class GateAdapter(FakeAdapter):
    def __init__(self, honors_abort: bool = True) -> None:
        super().__init__()
        self.supports_abort = honors_abort
        self.honors_abort = honors_abort
        self.gates: dict[str, threading.Event] = defaultdict(threading.Event)
        self.started: dict[str, threading.Event] = defaultdict(threading.Event)
        self.budgets: dict[str, list[Budget]] = defaultdict(list)
        self.log: list[tuple[str, str]] = []
        self._lock = threading.Lock()
        self.running = 0
        self.max_running = 0

    def count(self, event: str, tag: str) -> int:
        with self._lock:
            return sum(1 for e, t in self.log if (e, t) == (event, tag))

    def _hold(self, tag: str, budget: Budget) -> None:
        with self._lock:
            self.running += 1
            self.max_running = max(self.max_running, self.running)
            self.log.append(("start", tag))
            self.budgets[tag].append(budget)
        self.started[tag].set()
        try:
            while not self.gates[tag].is_set():
                if self.honors_abort and budget.abort is not None and budget.abort.is_set():
                    with self._lock:
                        self.log.append(("abort", tag))
                    raise ProviderError("preempted")
                if time.monotonic() >= budget.deadline:
                    with self._lock:
                        self.log.append(("deadline", tag))
                    raise ProviderError("deadline")
                self.gates[tag].wait(0.002)
            with self._lock:
                self.log.append(("done", tag))
        finally:
            with self._lock:
                self.running -= 1

    def chat(self, call: ChatCall, budget: Budget) -> ChatReply:
        tag = call.messages[-1].content
        if tag.startswith(HOLD):
            self._hold(tag, budget)
        else:
            with self._lock:
                self.budgets[tag].append(budget)
        return super().chat(call, budget)

    def chat_stream(self, call, budget, *, stream_deadline):
        tag = call.messages[-1].content
        if tag.startswith(HOLD):
            self._hold(tag, budget)
        return super().chat_stream(call, budget, stream_deadline=stream_deadline)


def make_runtime(tmp_path, adapter=None, *, limit=1, overrides=None, **settings_kw):
    """A runtime over fake models with the given concurrency settings. The caller shuts it down."""
    path = write_registry(tmp_path, MODELS, TASKS)
    settings_kw.setdefault("live_backoff_s", 0.01)
    for prefix, attempt in (("live", 25), ("background", 120)):  # the settings need attempt_s <= call_s
        call_s = settings_kw.get(f"{prefix}_call_s")
        if call_s is not None:
            settings_kw.setdefault(f"{prefix}_attempt_s", min(attempt, call_s))
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
        backend_concurrency=limit, backend_concurrency_overrides=overrides or {}, **settings_kw))
    adapter = adapter or GateAdapter()
    sink = MemorySink()
    rt = build_runtime(settings, adapters={"fake": adapter, "ollama": FakeAdapter(), "azure": FakeAdapter()},
                       meter=AsyncMeter(sink, flush_interval_s=0.02),
                       limiters=Limiters(limit, overrides, time.monotonic))
    rt.test_sink, rt.test_adapter = sink, adapter
    return rt


class Call(threading.Thread):
    """Runs `fn()` in a thread; keeps the result or the exception and the time it took."""

    def __init__(self, fn) -> None:
        super().__init__(daemon=True)
        self._fn = fn
        self.result = None
        self.error: BaseException | None = None
        self.elapsed = 0.0
        self.finished = threading.Event()

    def run(self) -> None:
        t0 = time.monotonic()
        try:
            self.result = self._fn()
        except BaseException as exc:  # noqa: BLE001
            self.error = exc
        self.elapsed = time.monotonic() - t0
        self.finished.set()


def spawn(fn) -> Call:
    call = Call(fn)
    call.start()
    return call


def wait_until(predicate, what: str = "condition") -> None:
    end = time.monotonic() + T
    while not predicate():
        assert time.monotonic() < end, f"{what} not reached"
        time.sleep(0.001)


def rows(rt, **match):
    return [r for r in rt.test_sink.rows if all(getattr(r, k) == v for k, v in match.items())]
