"""Contract tracing at every launch path: a fresh interpreter per entry point and per module command line
(import or `--help` only, never a command that writes), plus the real-module checks of the iterator and cache cases."""
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import BaseModel

from kernel.config import InferenceSettings, Settings
from kernel.telemetry.testing import captured_telemetry
from modules.inference import contract as inference_contract
from modules.inference.adapters.base import StreamEvent
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.meter import AsyncMeter, MemorySink
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry
from modules.voice import contract as voice_contract

PLATFORM = Path(__file__).resolve().parents[2]
ENTRY_POINTS = ("app.api", "app.worker", "app.voice", "app.cli")
COMMAND_LINES = sorted(path.parent.name for path in (PLATFORM / "modules").glob("*/__main__.py"))
CONTRACT_DIRECTORIES = sorted(path.parent.name for path in (PLATFORM / "modules").glob("*/contract.py"))

SCRIPT = r"""
import glob, importlib, json, os, runpy, sys

kind, target = sys.argv[1], sys.argv[2]
if kind == "entry":
    importlib.import_module(target)
else:
    sys.argv = ["python -m modules." + target, "--help"]
    try:
        runpy.run_module("modules." + target, run_name="__main__", alter_sys=True)
    except SystemExit:
        pass
for extra in ("modules.proc_or.adapters.http", "modules.proc_contracts.adapters.http"):
    importlib.import_module(extra)
names = sorted(os.path.basename(os.path.dirname(p)) for p in glob.glob("modules/*/contract.py"))
for name in names:
    importlib.import_module("modules." + name + ".contract")

from kernel.telemetry.contracts import _eligible

untraced, foreign, wrapped_total = [], [], 0
originals = {}
for name in names:
    contract = sys.modules["modules." + name + ".contract"]
    for attr, obj in list(vars(contract).items()):
        if attr.startswith("_"):
            continue
        if _eligible(contract.__name__, obj):
            untraced.append(contract.__name__ + "." + attr)
        elif getattr(obj, "__afi_traced__", False):
            wrapped_total += 1
            original = getattr(obj, "__wrapped__", None)
            if original is not None:
                originals[id(original)] = (name, attr)
for holder_name, holder in list(sys.modules.items()):
    if holder is None or not holder_name.startswith(("modules.", "app.")):
        continue
    for attr, value in list(getattr(holder, "__dict__", {}).items()):
        hit = originals.get(id(value))
        if hit is None:
            continue
        if holder_name == "modules." + hit[0] or holder_name.startswith("modules." + hit[0] + "."):
            continue
        foreign.append([holder_name, attr])
loaded_adapters = [m for m in ("modules.proc_or.adapters.http", "modules.proc_contracts.adapters.http")
                   if m in sys.modules]
print(json.dumps({"untraced": untraced, "foreign": foreign, "count": len(names), "wrapped": wrapped_total,
                  "adapters": loaded_adapters}))
"""


def _run(kind: str, target: str) -> dict:
    env = os.environ.copy()
    env.update({"AFI_TELEMETRY_TRACES": "none", "AFI_TELEMETRY_METRICS": "none"})
    for name in ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
        env.pop(name, None)
    done = subprocess.run([sys.executable, "-c", SCRIPT, kind, target], cwd=PLATFORM, env=env,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, f"{kind} {target}: exit {done.returncode}: {done.stderr[-800:]}"
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("entry", ENTRY_POINTS)
def test_entry_points_trace_every_contract(entry):
    result = _run("entry", entry)
    assert result["untraced"] == []
    assert result["foreign"] == []
    assert result["wrapped"] > 0


@pytest.mark.parametrize("module", COMMAND_LINES)
def test_module_command_lines_trace_every_contract(module):
    result = _run("command", module)
    assert result["untraced"] == []
    assert result["foreign"] == []
    assert result["wrapped"] > 0


def test_no_foreign_module_binds_an_unwrapped_original():
    result = _run("entry", "app.api")
    assert result["foreign"] == []
    assert result["adapters"] == ["modules.proc_or.adapters.http", "modules.proc_contracts.adapters.http"]


def test_contract_count_matches_directories():
    result = _run("entry", "app.cli")
    assert result["count"] == len(CONTRACT_DIRECTORIES)
    assert result["count"] > 0


def test_command_lines_are_discovered():
    assert COMMAND_LINES, "no modules/*/__main__.py found"


def test_inference_stream_keeps_its_span_open_across_iteration(tmp_path):
    events = [StreamEvent(text="a"), StreamEvent(text="b"), StreamEvent(done=True, input_tokens=1, output_tokens=2)]

    class Scripted(FakeAdapter):
        def chat_stream(self, call, budget, *, stream_deadline):
            yield from events

    tasks = [{"task": "proc.gen", "operation": "generate", "priority": "live", "model": "fake.a"}]
    path = write_registry(tmp_path, [fake_model("fake.a")], tasks)
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False))
    rt = build_runtime(settings, adapters={"fake": Scripted()}, cache=None,
                       meter=AsyncMeter(MemorySink(), flush_interval_s=0.05))
    assert inference_contract.stream.__afi_traced__ is True
    try:
        with captured_telemetry() as captured, use_runtime(rt):
            chunks = inference_contract.stream(inference_contract.GenerateRequest(
                task="proc.gen", messages=[{"role": "user", "content": "synthetic", "level": "public"}]))
            iterator = iter(chunks)
            first = next(iterator)
            assert first.done is False
            assert [s.name for s in captured.spans() if s.name == "inference.stream"] == []
            rest = list(iterator)
            assert rest[-1].done is True
            names = [s.name for s in captured.spans()]
            assert names.count("inference.stream") == 1
    finally:
        shutdown(rt, timeout_s=0.5)


def test_voice_lru_cache_function_is_wrapped_and_keeps_cache_clear():
    function = voice_contract.get_voice_settings
    assert function.__afi_traced__ is True
    assert callable(function.cache_clear) and callable(function.cache_info)
    function.cache_clear()
    first = function()
    assert function() is first
    assert function.cache_info().hits >= 1
    function.cache_clear()
    assert function.cache_info().currsize == 0


def _held_callables(value, depth=0):
    """Callables a module-level value holds: itself, its list/tuple/set items, dict values, pydantic field values,
    one level deep plus nested lists and tuples."""
    if callable(value) and not isinstance(value, type):
        yield value
    if isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from _held_callables(item, depth + 1)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _held_callables(item, depth + 1)
    elif isinstance(value, BaseModel) and depth == 0:
        for name in type(value).model_fields:
            yield from _held_callables(getattr(value, name), depth + 1)
    elif isinstance(value, BaseModel):
        for name in type(value).model_fields:
            yield from _held_callables(getattr(value, name), depth + 1)


@pytest.mark.parametrize("module", CONTRACT_DIRECTORIES)
def test_no_contract_value_holds_an_unwrapped_original(module):
    contract = importlib.import_module(f"modules.{module}.contract")
    originals = {}
    for attr, obj in vars(contract).items():
        original = getattr(obj, "__wrapped__", None)
        if getattr(obj, "__afi_traced__", False) and original is not None:
            originals[id(original)] = attr
    offenders = []
    for attr, value in vars(contract).items():
        if attr.startswith("__") or id(value) in originals:
            continue
        for held in _held_callables(value):
            if id(held) in originals:
                offenders.append(f"{attr} holds the original of {originals[id(held)]}")
    assert offenders == []
