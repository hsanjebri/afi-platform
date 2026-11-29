"""Shared fixtures for the Langfuse trace tests (#20): a migrated temporary database, a runtime whose meter
writes to it through the real `SqlSink`, and sentinel values that must never reach a trace store."""
from contextlib import contextmanager

import pytest
from sqlalchemy import text

from kernel.db import db_available
from kernel.migrations import upgrade
from kernel.testing import guarded_engine, temporary_database
from modules.inference.meter import AsyncMeter, SqlSink
from modules.inference.runtime import shutdown, use_runtime
from modules.inference.tests.fake_http_server import FakeHTTPServer
from modules.inference.tests.guards_double import MemoryGuards
from modules.inference.tests.openai_fixtures import build_runtime, openai_handler, write_standard_registry

# fake values only
PERSON = "Sentinelle Fakename"
REFERENCE = "REF-SENTINEL-0001"
EMAIL = "sentinel.person@example.org"
PHONE = "+216 99 999 999"

SENTINELS = (PERSON, REFERENCE, EMAIL, PHONE, "Fakename", "sentinel.person", "99 999 999")


@pytest.fixture
def migrated():
    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            yield engine
        finally:
            engine.dispose()


@contextmanager
def traced_runtime(tmp_path, engine, behaviours=None, *, trace_enabled=True):
    """Yields (runtime, servers). The runtime is installed; the meter is flushed on exit."""
    luna = FakeHTTPServer(openai_handler(behaviours or {}))
    olla = FakeHTTPServer(openai_handler(behaviours or {}))
    meter = AsyncMeter(SqlSink(guarded_engine(str(engine.url.render_as_string(hide_password=False)))),
                       flush_interval_s=0.05)
    rt = build_runtime(write_standard_registry(tmp_path), {"lunaroute": luna, "ollama": olla}, meter=meter,
                       guards=MemoryGuards())
    rt.trace_enabled = trace_enabled
    try:
        with luna, olla, use_runtime(rt):
            yield rt, {"lunaroute": luna, "ollama": olla}
        meter.flush(10.0)
        assert meter.stats()["lost"] == 0
    finally:
        shutdown(rt)


def everything_stored(engine) -> str:
    """Every cell of every table the trace path may write, as one string."""
    out = []
    with engine.connect() as conn:
        for table in ("calls", "trace_payloads", "trace_deliveries"):
            for row in conn.execute(text(f"SELECT * FROM inference.{table}")):
                out.append(repr(tuple(row)))
    return "\n".join(out)


def payloads(engine) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(
            "SELECT c.outcome, c.model, p.input_text, p.output_text, p.text_status "
            "FROM inference.trace_payloads p JOIN inference.calls c ON c.id = p.call_id ORDER BY c.id"))]
