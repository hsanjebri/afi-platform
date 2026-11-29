import json
import logging
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import uvicorn
import uvicorn.config

from app import api, voice
from kernel.telemetry import asgi, tracing
from kernel.telemetry.asgi import TelemetryMiddleware
from kernel.telemetry.testing import preserved_logging

PLATFORM = Path(__file__).resolve().parents[2]

PROBE = """
import json, logging, sys
sys.path.insert(0, sys.argv[1])
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)
reader = InMemoryMetricReader()
metrics.set_meter_provider(MeterProvider(metric_readers=[reader]))

class Catcher(logging.Handler):
    def __init__(self):
        super().__init__(0)
        self.texts = []
    def emit(self, record):
        if not record.name.startswith(("httpx", "httpcore", "asyncio")):
            self.texts.append(record.name + repr(record.__dict__))

catcher = Catcher()
logging.getLogger().addHandler(catcher)
logging.getLogger().setLevel(0)

from fastapi import FastAPI
from fastapi.testclient import TestClient
from kernel.telemetry.asgi import fastapi_kwargs

kwargs = fastapi_kwargs() if sys.argv[2] == "off" else {}
local = FastAPI(**kwargs)

@local.post("/items")
def items(body: dict) -> dict:
    return {"ok": 1}

from app.voice import app as voice_app
TestClient(voice_app).get("/health")
TestClient(local).post("/items?q=SENTINEL-query", json={"v": "SENTINEL-body"})
data = reader.get_metrics_data()
points = sum(len(m.data.data_points) for r in (data.resource_metrics if data else ())
             for s in r.scope_metrics for m in s.metrics)
spans = exporter.get_finished_spans()
seen = repr([(s.name, dict(s.attributes)) for s in spans]) + "".join(catcher.texts)
print(json.dumps({"spans": len(spans), "points": points, "logs": len(catcher.texts),
                  "sentinel": "SENTINEL" in seen}))
"""


def probe(mode: str) -> dict:
    env = {"FASTAPI_OTEL_AUTO_CONFIGURE": "true", "PATH": "/usr/bin:/bin"}
    done = subprocess.run(
        [sys.executable, "-I", "-c", PROBE, str(PLATFORM), mode],
        capture_output=True, text=True, timeout=120, cwd=PLATFORM, env=env,
    )
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def _middleware(app):
    return [m for m in app.user_middleware if m.cls is TelemetryMiddleware]


def test_api_and_voice_have_middleware():
    assert [m.kwargs for m in _middleware(api.app)] == [{"service": "api"}]
    assert [m.kwargs for m in _middleware(voice.app)] == [{"service": "voice"}]


def test_fastapi_native_telemetry_records_nothing():
    """G6, R2-4: with auto-configure on and global providers set, our apps leave no native trace.
    The control run (no kwargs) proves the probe can see native telemetry at all."""
    control = probe("on")
    assert control["spans"] > 0 and control["points"] > 0  # the probe is not blind
    off = probe("off")
    assert off["spans"] == 0
    assert off["points"] == 0
    assert off["logs"] == 0
    assert off["sentinel"] is False


def test_fastapi_kwargs_capability_check():
    class Old:
        def __init__(self, title: str = "") -> None:
            pass

    class New:
        def __init__(self, title: str = "", telemetry: dict | None = None) -> None:
            pass

    assert asgi.fastapi_kwargs(Old) == {}
    assert asgi.fastapi_kwargs(New) == {"telemetry": asgi.NATIVE_TELEMETRY_OFF}


def test_uvicorn_handlers_do_not_come_back_after_the_lifespan(monkeypatch):
    """uvicorn.Config applies uvicorn's own logging config when built; the lifespan configures ours after."""
    @contextmanager
    def no_bus(*_a, **_k):
        yield

    monkeypatch.setattr(voice, "connected", no_bus)
    from fastapi.testclient import TestClient

    previous = tracing.get_state()
    with preserved_logging():
        uvicorn.Config(voice.app)  # builds uvicorn's handlers
        assert logging.getLogger("uvicorn").handlers
        with TestClient(voice.app):  # runs the lifespan
            for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
                assert not logging.getLogger(name).handlers, name
            assert any(getattr(h, "_afi_telemetry", False) for h in logging.getLogger().handlers)
    tracing._install(previous, shut_previous=False)
