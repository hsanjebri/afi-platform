"""The refusal path against a real database: the `blocked` row is written by the meter's writer thread,
never by the calling thread. Runs in a registered temporary database reached through the guard."""
import threading

import pytest
from sqlalchemy import event, text

from kernel.db import db_available
from kernel.migrations import upgrade
from kernel.testing import guarded_engine, temporary_database
from modules.inference.contract import GenerateRequest, PolicyBlocked, generate
from modules.inference.meter import AsyncMeter, SqlSink
from modules.inference.runtime import shutdown, use_runtime
from modules.inference.tests.netaudit import NetworkAudit
from modules.inference.tests.openai_fixtures import build_runtime, write_standard_registry

pytestmark = pytest.mark.integration


@pytest.fixture
def migrated():
    if not db_available():
        pytest.skip("PostgreSQL not reachable")
    with temporary_database() as url:
        engine = guarded_engine(url)
        try:
            upgrade(engine=engine)
            yield url, engine
        finally:
            engine.dispose()


def test_blocked_call_is_recorded_by_the_writer_thread(migrated, tmp_path):
    url, _ = migrated
    sink_engine = guarded_engine(url)
    connect_threads: list[int] = []

    @event.listens_for(sink_engine, "do_connect")
    def _record_thread(dialect, conn_rec, cargs, cparams):
        connect_threads.append(threading.get_ident())  # returns None: the real connect goes on

    meter = AsyncMeter(SqlSink(sink_engine), flush_interval_s=0.05)
    rt = build_runtime(write_standard_registry(tmp_path), {}, meter=meter)
    caller = threading.get_ident()
    try:
        with use_runtime(rt), NetworkAudit() as audit:
            with pytest.raises(PolicyBlocked):
                generate(GenerateRequest(task="proc.only_luna", messages=[
                    {"role": "user", "content": "texte confidentiel", "level": "confidential"}]))
            assert audit.on_thread(caller) == []
        meter.flush(10.0)
        assert meter.stats()["written"] == 1 and meter.stats()["lost"] == 0
    finally:
        shutdown(rt)
    check = guarded_engine(url)
    try:
        with check.connect() as conn:
            rows = conn.execute(text("SELECT outcome, attempt, provider, model, data_level, task "
                                     "FROM inference.calls")).all()
    finally:
        check.dispose()
    assert [tuple(r) for r in rows] == [("blocked", 0, None, None, "confidential", "proc.only_luna")]
    assert connect_threads and caller not in connect_threads  # the writer thread connected, not the caller
