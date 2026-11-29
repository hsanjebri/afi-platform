import asyncio
import functools
import gc
import importlib
import sys
import textwrap
import time
import types
import typing

import pytest
from pydantic import BaseModel

from kernel.telemetry import clear_recent_calls, install_contract_tracing, module_stats, recent_calls, trace_contract
from kernel.telemetry.testing import captured_telemetry, text_of_span

SENTINEL = "SENTINEL-7f3a"
FAKE = "modules.fake_mod.contract"

SOURCE = '''
import contextlib
import functools
import typing
from pydantic import BaseModel

import kernel.config
from kernel.config import get_settings
from modules.fake_mod_assistant.service import assistant_function

Ident = typing.NewType("Ident", str)


class Model(BaseModel):
    value: int = 1


class Plain:
    pass


class ChunkStream:
    def __init__(self, items, fail_at=None):
        self.items, self.index, self.fail_at, self.closed = list(items), 0, fail_at, False

    def __iter__(self):
        return self

    def __next__(self):
        if self.fail_at is not None and self.index == self.fail_at:
            raise RuntimeError(%(sentinel)r)
        if self.index >= len(self.items):
            raise StopIteration
        self.index += 1
        return self.items[self.index - 1]

    def close(self):
        self.closed = True


def _helper():
    return 1


def add(a, b):
    return a + b


def boom(text):
    raise ValueError(text)


async def fetch(value):
    return value


async def afail(text):
    raise ValueError(text)


@functools.lru_cache(maxsize=None)
def cached(value):
    return value


@contextlib.contextmanager
def scoped(value):
    yield value


def numbers(count):
    for i in range(count):
        yield i


def stream(items, fail_at=None):
    return ChunkStream(items, fail_at)


def as_list():
    return [1, 2]


def as_dict():
    return {"a": 1}


def as_model():
    return Model()
''' % {"sentinel": SENTINEL}


@pytest.fixture(autouse=True)
def _fake_modules():
    clear_recent_calls()
    yield
    for name in [n for n in sys.modules if n.startswith("modules.fake_mod")]:
        del sys.modules[name]
        parent, _, child = name.rpartition(".")
        if parent in sys.modules and hasattr(sys.modules[parent], child):
            delattr(sys.modules[parent], child)
    clear_recent_calls()


def _module(name: str, source: str) -> types.ModuleType:
    module = types.ModuleType(name)
    sys.modules[name] = module
    exec(compile(source, name, "exec"), module.__dict__)
    return module


def _assistant() -> None:
    _module("modules.fake_mod_assistant.service", "def assistant_function():\n    return 1\n")


def _contract(source: str = SOURCE) -> types.ModuleType:
    _assistant()
    module = _module(FAKE, source)
    trace_contract(FAKE)
    return module


def test_wraps_own_public_callables_only():
    _assistant()
    module = _module(FAKE, SOURCE)
    originals = {n: getattr(module, n) for n in ("Model", "Plain", "ChunkStream", "Ident", "_helper", "get_settings",
                                                 "assistant_function")}
    trace_contract(FAKE)
    for name, original in originals.items():
        assert getattr(module, name) is original, name
    for name in ("add", "boom", "fetch", "cached", "scoped", "numbers", "stream"):
        assert getattr(module, name).__afi_traced__ is True
        assert getattr(module, name).__afi_span__ == f"fake_mod.{name}"
    with pytest.raises(ValueError):
        trace_contract("modules.fake_mod.service")


def test_lru_cache_wrapper_traced_and_cache_clear_forwarded():
    module = _contract()
    assert module.cached(1) == 1
    assert module.cached.cache_info().currsize == 1
    module.cached.cache_clear()
    assert module.cached.cache_info().currsize == 0
    assert module.cached.__afi_traced__ is True


def test_hook_wraps_on_import_before_binding(tmp_path):
    package = tmp_path / "fake_mod"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "contract.py").write_text("def f():\n    return 7\n")
    (package / "adapter.py").write_text("from modules.fake_mod.contract import f\n")
    fake_package = types.ModuleType("modules.fake_mod")
    fake_package.__path__ = [str(package)]
    sys.modules["modules.fake_mod"] = fake_package
    install_contract_tracing()
    install_contract_tracing()
    assert sum(1 for f in sys.meta_path if getattr(f, "__afi_contract_finder__", False)) == 1
    importlib.invalidate_caches()
    adapter = importlib.import_module("modules.fake_mod.adapter")
    assert adapter.f.__afi_traced__ is True
    assert adapter.f() == 7
    assert adapter.f is sys.modules[FAKE].f


def test_span_name_and_parenting():
    module = _contract()
    with captured_telemetry() as cap:
        from kernel.telemetry import operation_span
        with operation_span("outer"):
            assert module.add(1, 2) == 3
        spans = {s.name: s for s in cap.spans()}
    assert set(spans) == {"outer", "fake_mod.add"}
    child = spans["fake_mod.add"]
    assert child.parent is not None and child.parent.span_id == spans["outer"].context.span_id
    assert dict(child.attributes) == {"afi.module": "fake_mod", "afi.operation": "add", "afi.outcome": "ok"}


def test_async_wrapper_stays_coroutine_function():
    module = _contract()
    assert asyncio.iscoroutinefunction(module.fetch)
    with captured_telemetry() as cap:
        assert asyncio.run(module.fetch(5)) == 5
        spans = cap.spans()
    assert [s.name for s in spans] == ["fake_mod.fetch"]
    assert recent_calls("fake_mod")[0].operation == "fetch"


def test_contextmanager_span_covers_with_body():
    module = _contract()
    with captured_telemetry() as cap:
        from kernel.telemetry import operation_span
        with module.scoped(1) as value:
            assert value == 1
            with operation_span("body"):
                pass
            assert not [s for s in cap.spans() if s.name == "fake_mod.scoped"]
        spans = {s.name: s for s in cap.spans()}
    assert spans["body"].parent.span_id == spans["fake_mod.scoped"].context.span_id
    assert spans["fake_mod.scoped"].end_time >= spans["body"].end_time


def test_generator_span_covers_iteration():
    module = _contract()
    with captured_telemetry() as cap:
        from kernel.telemetry import operation_span
        generator = module.numbers(3)
        assert cap.spans() == ()
        collected = []
        for value in generator:
            collected.append(value)
            with operation_span("step"):
                pass
        spans = cap.spans()
    assert collected == [0, 1, 2]
    names = [s.name for s in spans]
    assert names.count("fake_mod.numbers") == 1 and names.count("step") == 3
    parent = next(s for s in spans if s.name == "fake_mod.numbers")
    assert all(s.start_time >= parent.start_time and s.end_time <= parent.end_time
               for s in spans if s.name == "step")
    assert dict(parent.attributes)["afi.outcome"] == "ok"


def test_custom_iterator_proxied_keeps_isinstance_and_close():
    module = _contract()
    inner_class = module.ChunkStream
    with captured_telemetry() as cap:
        stream = module.stream(["a", "b"])
        assert isinstance(stream, inner_class)
        assert stream is iter(stream)
        assert next(stream) == "a"
        assert cap.spans() == ()
        stream.close()
        assert stream.closed is True
        spans = cap.spans()
    assert [s.name for s in spans] == ["fake_mod.stream"]
    assert dict(spans[0].attributes)["afi.outcome"] == "ok"
    with captured_telemetry() as cap:
        stream = module.stream(["a"])
        del stream
        gc.collect()
        assert [s.name for s in cap.spans()] == ["fake_mod.stream"]


def test_iteration_error_records_class_only():
    module = _contract()
    with captured_telemetry() as cap:
        stream = module.stream(["a", "b"], fail_at=1)
        assert next(stream) == "a"
        with pytest.raises(RuntimeError):
            next(stream)
        spans = cap.spans()
    assert len(spans) == 1
    attributes = dict(spans[0].attributes)
    assert attributes["afi.outcome"] == "error" and attributes["error.type"] == "RuntimeError"
    assert SENTINEL not in text_of_span(spans[0])
    assert recent_calls("fake_mod")[0].error_type == "RuntimeError"


def test_builtin_iterables_returned_unchanged():
    module = _contract()
    assert type(module.as_list()) is list and module.as_list() == [1, 2]
    assert type(module.as_dict()) is dict
    result = module.as_model()
    assert isinstance(result, BaseModel) and type(result).__name__ == "Model"
    assert [c.operation for c in recent_calls("fake_mod")][:3] == ["as_model", "as_dict", "as_list"]


def test_span_carries_no_argument_result_or_exception_text():
    module = _contract()
    with captured_telemetry() as cap:
        assert module.add(SENTINEL, SENTINEL) == SENTINEL + SENTINEL
        assert module.fetch.__name__ == "fetch"
        assert asyncio.run(module.fetch(SENTINEL)) == SENTINEL
        with pytest.raises(ValueError):
            module.boom(SENTINEL)
        with pytest.raises(ValueError):
            asyncio.run(module.afail(SENTINEL))
        spans = cap.spans()
        points = cap.points()
    assert len(spans) == 4
    for span in spans:
        assert SENTINEL not in text_of_span(span)
        assert set(span.attributes) <= {"afi.module", "afi.operation", "afi.outcome", "error.type"}
    assert SENTINEL not in repr(points)
    assert SENTINEL not in repr([c.model_dump() for c in recent_calls()])


def test_same_exception_object_reraised():
    module = _contract()
    caught = None
    try:
        module.boom(SENTINEL)
    except ValueError as error:
        caught = error
    assert caught is not None and caught.args == (SENTINEL,)
    assert caught.__traceback__ is not None


def test_recorder_failure_does_not_change_result(monkeypatch):
    module = _contract()
    from kernel.telemetry import contracts, recent

    def failing(*args, **kwargs):
        raise RuntimeError("recorder down")

    monkeypatch.setattr(recent, "record_call", failing)
    monkeypatch.setattr(contracts, "record_measure", failing)
    assert module.add(1, 2) == 3
    with pytest.raises(ValueError):
        module.boom("x")
    assert list(module.numbers(2)) == [0, 1]


def test_metric_attributes_are_bounded():
    module = _contract(SOURCE + "\ndef BadName():\n    return 1\n")
    with captured_telemetry() as cap:
        assert module.add(1, 2) == 3
        assert module.BadName() == 1
        points = cap.points()
    calls = [(a, v) for n, a, v in points if n == "afi.contract.calls"]
    assert {a["afi.operation"] for a, _ in calls} == {"add", "invalid"}
    for attributes, _ in calls:
        assert set(attributes) == {"afi.module", "afi.operation", "afi.outcome"}
        assert attributes["afi.outcome"] == "ok" and attributes["afi.module"] == "fake_mod"


def test_double_trace_is_noop():
    module = _contract()
    wrapper = module.add
    trace_contract(FAKE)
    assert module.add is wrapper
    assert wrapper.__wrapped__(1, 2) == 3


def test_monkeypatch_on_contract_attribute_still_wins(monkeypatch):
    module = _contract()
    monkeypatch.setattr(module, "add", lambda a, b: "patched")
    assert module.add(1, 2) == "patched"
    assert recent_calls("fake_mod") == []


def test_overhead_is_small():
    module = _contract()
    count = 2000
    started = time.perf_counter()
    for _ in range(count):
        module.add(1, 2)
    average_ms = (time.perf_counter() - started) * 1000 / count
    assert module_stats("fake_mod").calls == 200
    assert average_ms < 0.5
