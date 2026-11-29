"""Runtime wiring: one registry, one set of adapters, one cache and one meter per process.

`runtime()` builds the default lazily and without I/O: no name is resolved, no socket opened, no
Redis or database connection made (the cache and the meter connect on first use, on their own
threads). A provider with no URL, or no key where one is required, is not an error here: its
adapter answers `not_configured` when called. Tests build an isolated runtime with
`build_runtime` and install it with `use_runtime`; `shutdown` stops the meter's writer thread and
closes the guards runner (its fixed daemon workers are started at build, with no I/O).
Nothing here logs or stores a prompt, an option, a reply or a key.
"""
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from kernel.config import InferenceSettings, Settings, get_settings
from modules.inference.adapters.anthropic import AnthropicAdapter
from modules.inference.adapters.azure_speech import AzureSpeechAdapter
from modules.inference.adapters.base import Adapter
from modules.inference.adapters.cohere_speech import CohereTranscribeAdapter
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.adapters.http_client import GuardedHttpClient
from modules.inference.adapters.openai import OpenAIAdapter
from modules.inference.adapters.openai_compat import OpenAICompatAdapter
from modules.inference.adapters.tapra_speech import TapraSpeechAdapter
from modules.inference.cache import BoundedCache, NullCache, RedisCache
from modules.inference.limiter import Limiter, Limiters, MemoryLimiter, RedisLeaseStore, RedisLimiter
from modules.inference.locality import addresses_are_local, effective_clearance
from modules.inference.meter import AsyncMeter, MemorySink, NullMeter, SqlSink
from modules.inference.protection import ContractGuards, GuardRunner, GuardsPort
from modules.inference.recording import AsyncRecorder, DisabledRecorder
from modules.inference.recording_store import RecordingStore, build_store
from modules.inference.quota import MonthlyQuota, RedisCounter
from modules.inference.registry import Registry, load_registry

NOT_BUILT: list[str] = []


@dataclass
class Runtime:
    registry: Registry
    adapters: dict[str, Adapter]
    cache: BoundedCache | NullCache
    meter: AsyncMeter | NullMeter
    settings: InferenceSettings
    base_urls: dict[str, str | None]
    guards: GuardsPort
    guard_runner: GuardRunner
    scan_runner: GuardRunner
    limiters: Limiters
    recording_store: RecordingStore
    recorder: AsyncRecorder | DisabledRecorder
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    limiter: Limiter = field(default_factory=MemoryLimiter)
    _closed: bool = field(default=False, repr=False)


def build_runtime(
    settings: Settings | None = None,
    *,
    adapters: dict[str, Adapter] | None = None,
    cache: BoundedCache | NullCache | None = None,
    meter: AsyncMeter | NullMeter | None = None,
    guards: GuardsPort | None = None,
    limiters: Limiters | None = None,
    recorder: AsyncRecorder | DisabledRecorder | None = None,
    recording_store: RecordingStore | None = None,
    limiter: Limiter | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Runtime:
    """Build an isolated runtime from settings. Any part can be replaced (tests); no I/O is done."""
    settings = settings or get_settings()
    inf = settings.inference
    registry = load_registry(inf.registry_path, allow_fake=inf.allow_fake)
    base_urls: dict[str, str | None] = {"lunaroute": inf.lunaroute_base_url, "ollama": inf.ollama_base_url,
                                           "anthropic": inf.anthropic_base_url, "openai": inf.openai_base_url,
                                           "azure": None, "cohere": None, "tapra": None}

    if adapters is None:
        local_hosts = inf.local_host_names
        http = GuardedHttpClient(is_local=lambda host, addrs: addresses_are_local(host, addrs, local_hosts))
        adapters = {
            "lunaroute": OpenAICompatAdapter(
                "lunaroute", inf.lunaroute_base_url, http, inf.lunaroute_api_key, require_key=True
            ),
            "ollama": OpenAICompatAdapter("ollama", inf.ollama_base_url, http, None, require_key=False),
        }
        # fallback providers: built without I/O and off in the registry; with no URL or key they answer not_configured
        adapters["anthropic"] = AnthropicAdapter(
            "anthropic", inf.anthropic_base_url, http, inf.anthropic_api_key, require_key=True)
        adapters["openai"] = OpenAIAdapter(inf.openai_base_url, http, inf.openai_api_key, require_key=True)
        adapters["azure"] = AzureSpeechAdapter(inf.azure_speech_region, http, inf.azure_speech_key)
        quota = MonthlyQuota("cohere", inf.cohere_monthly_calls, inf.cohere_reserve_calls, inf.cohere_use_reserve,
                             RedisCounter(settings.redis_url, socket_timeout_s=inf.cache_timeout_s),
                             breaker_s=inf.cache_breaker_s)
        adapters["cohere"] = CohereTranscribeAdapter(http, inf.cohere_api_key, quota)
        adapters["tapra"] = TapraSpeechAdapter(inf.tapra_api_key, http)
        if inf.allow_fake:
            adapters["fake"] = FakeAdapter()

    if cache is None:
        if inf.cache_enabled:
            cache = BoundedCache(
                RedisCache(settings.redis_url, socket_timeout_s=inf.cache_timeout_s), breaker_s=inf.cache_breaker_s
            )
        else:
            cache = NullCache()

    if meter is None:
        if inf.meter == "sql":
            sink = SqlSink(statement_timeout_ms=inf.meter_statement_timeout_ms, database_url=settings.database_url)
            meter = AsyncMeter(sink, queue_max=inf.meter_queue_max, flush_interval_s=inf.meter_flush_interval_s)
        elif inf.meter == "memory":
            meter = AsyncMeter(MemorySink(), queue_max=inf.meter_queue_max, flush_interval_s=inf.meter_flush_interval_s)
        else:
            meter = NullMeter()

    if limiter is None:
        if inf.limiter_redis_enabled:
            limiter = RedisLimiter(
                RedisLeaseStore(settings.redis_url, socket_timeout_s=inf.limiter_timeout_s),
                grace_s=max(inf.live_call_s, inf.background_call_s) + inf.lease_margin_s,
                lease_margin_s=inf.lease_margin_s, breaker_s=inf.limiter_breaker_s,
                release_timeout_s=inf.limiter_timeout_s)
        else:
            limiter = MemoryLimiter()

    guards = guards if guards is not None else ContractGuards()
    if recording_store is None:
        recording_store = build_store(settings)
    # the recorder owns its (stateless, pure) guards: a call path's injected guards count only its own calls
    if recorder is None:  # the store is kept either way: the retention purge never depends on the setting
        recorder = (AsyncRecorder(recording_store, ContractGuards(), queue_max=inf.recording_queue_max)
                    if inf.recording_enabled else DisabledRecorder())
    guard_runner = GuardRunner(inf.guards_workers, inf.guards_timeout_s, inf.guards_breaker_s, clock)
    scan_runner = GuardRunner(inf.guards_workers, inf.guards_timeout_s, inf.guards_breaker_s, clock)
    if limiters is None:
        limiters = Limiters(inf.backend_concurrency, inf.backend_concurrency_overrides, clock)
    return Runtime(registry=registry, adapters=adapters, cache=cache, meter=meter, settings=inf,
                   base_urls=base_urls, guards=guards, guard_runner=guard_runner, scan_runner=scan_runner,
                   recording_store=recording_store, recorder=recorder, limiters=limiters, clock=clock, sleep=sleep,
                   limiter=limiter)


_lock = threading.Lock()
_default: Runtime | None = None
_override: Runtime | None = None


def runtime() -> Runtime:
    """The runtime in use: the one installed by `use_runtime`, else the process default (built once)."""
    global _default
    current = _override
    if current is not None:
        return current
    with _lock:
        if _default is None:
            _default = build_runtime()
        return _default


@contextmanager
def use_runtime(rt: Runtime) -> Iterator[Runtime]:
    """Install `rt` for the block and restore the previous one after. The caller owns `rt`'s shutdown."""
    global _override
    with _lock:
        previous, _override = _override, rt
    try:
        yield rt
    finally:
        with _lock:
            _override = previous


def shutdown(rt: Runtime, timeout_s: float = 2.0) -> None:
    """Flush and stop the meter's writer thread and close the adapters. Never raises."""
    if rt._closed:
        return
    rt._closed = True
    try:
        rt.recorder.close(timeout_s)  # drain the redaction queue before the stores go away
    except Exception:  # noqa: BLE001
        pass
    try:
        rt.meter.close(timeout_s)
        getattr(rt.cache, "close", lambda: None)()
    except Exception:  # noqa: BLE001 - shutdown must not fail
        pass
    for adapter in rt.adapters.values():
        try:
            adapter.close()
        except Exception:  # noqa: BLE001
            pass
    for runner in (rt.guard_runner, rt.scan_runner):
        try:
            runner.close()
        except Exception:  # noqa: BLE001
            pass
    for owner in (getattr(rt.meter, "_sink", None), rt.recording_store):
        engine = getattr(owner, "engine", None)
        if engine is not None:
            try:
                engine.dispose()
            except Exception:  # noqa: BLE001
                pass


def reset_runtime() -> None:
    """Shut down and forget the process default (the next `runtime()` builds a fresh one)."""
    global _default
    with _lock:
        rt, _default = _default, None
    if rt is not None:
        shutdown(rt)


def describe(rt: Runtime) -> dict:
    """Facts for `health()`: counts, flags and statuses. Never a URL, a host or a key."""
    s = rt.settings
    local = {
        provider: effective_clearance("confidential", provider, rt.base_urls.get(provider), s.local_host_names)
        == "confidential"
        for provider in ("ollama",)
    }
    if "fake" in rt.adapters:
        local["fake"] = True
    capped = [m for m in rt.registry.list_models() if m.max_concurrent is not None]
    return {
        "tasks": len(rt.registry.list_tasks()),
        "models": len(rt.registry.list_models()),
        "providers_configured": {
            "lunaroute": bool(rt.base_urls.get("lunaroute") and s.lunaroute_api_key
                              and s.lunaroute_api_key.get_secret_value().strip()),
            "ollama": bool(rt.base_urls.get("ollama")),
            "anthropic": bool(rt.base_urls.get("anthropic") and s.anthropic_api_key
                              and s.anthropic_api_key.get_secret_value().strip()),
            "openai": bool(rt.base_urls.get("openai") and s.openai_api_key
                           and s.openai_api_key.get_secret_value().strip()),
            "azure": bool(s.azure_speech_region and s.azure_speech_key
                          and s.azure_speech_key.get_secret_value().strip()),
            "cohere": bool(s.cohere_api_key and s.cohere_api_key.get_secret_value().strip()),
            "tapra": bool(s.tapra_api_key and s.tapra_api_key.get_secret_value().strip()),
            "fake": "fake" in rt.adapters,
        },
        "local_destinations": local,
        "cache": type(rt.cache).__name__,
        "limiter": type(rt.limiter).__name__,
        "capped_models": len(capped),
        # a reserve equal to the cap keeps every night call off the model: a misconfiguration worth showing
        "background_starved_models": [m.id for m in capped if m.live_reserve >= (m.max_concurrent or 0)],
        "meter": type(rt.meter).__name__,
        "meter_stats": rt.meter.stats(),
        "recording_enabled": s.recording_enabled,
        "recording_stats": rt.recorder.stats().model_dump(),
        "guards": rt.guard_runner.stats(),
        "guards_scan": rt.scan_runner.stats(),
        "limiters": {provider: state.model_dump() for provider, state in rt.limiters.snapshot().items()},
        "not_built": list(NOT_BUILT),
    }
