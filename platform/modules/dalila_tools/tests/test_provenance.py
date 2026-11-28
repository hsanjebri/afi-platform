from datetime import datetime, timezone

import pytest

from modules.dalila_data.contract import ImportReport
from modules.dalila_tools import config as cfgmod
from modules.dalila_tools import provenance, service
from modules.dalila_tools.models import MAX_LISTED_ROWS, DataChanged, DataNotImported
from modules.dalila_tools.tests.real import REAL, require_real_import

FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _report(run_id: str) -> ImportReport:
    return ImportReport(run_id=run_id, finished_at=FINISHED, content_sha256=f"digest-{run_id}", rows={}, issues={})


class FakeReads:
    """last_import answers the scripted run ids in turn (None for no import)."""

    def __init__(self, run_ids):
        self.run_ids = list(run_ids)
        self.calls = 0

    def last_import(self):
        run_id = self.run_ids[self.calls]
        self.calls += 1
        return None if run_id is None else _report(run_id)


def _counting():
    runs = []
    return runs, lambda: runs.append(1) or len(runs)


class RaisingReads:
    """last_import raises the given error, as dalila_data does on a database whose schema was never migrated."""

    def __init__(self, exc):
        self.exc = exc

    def last_import(self):
        raise self.exc


def test_unmigrated_schema_counts_as_no_import():
    runs, fn = _counting()
    error = RuntimeError("schema dalila_data is not migrated: run python -m kernel.migrations upgrade")
    with service.use_reads(RaisingReads(error)), pytest.raises(DataNotImported):
        provenance.read_consistently(fn)
    assert runs == []


def test_other_runtime_errors_still_propagate():
    with service.use_reads(RaisingReads(RuntimeError("connection reset"))), pytest.raises(RuntimeError) as caught:
        provenance.read_consistently(lambda: 1)
    assert not isinstance(caught.value, DataNotImported)


def test_no_import_raises():
    runs, fn = _counting()
    with service.use_reads(FakeReads([None])), pytest.raises(DataNotImported):
        provenance.read_consistently(fn)
    assert runs == []


def test_import_vanishing_during_the_read_raises():
    runs, fn = _counting()
    with service.use_reads(FakeReads(["a", None])), pytest.raises(DataNotImported):
        provenance.read_consistently(fn)


def test_stable_version_is_returned():
    runs, fn = _counting()
    fake = FakeReads(["a", "a"])
    with service.use_reads(fake):
        value, version = provenance.read_consistently(fn)
    assert value == 1 and len(runs) == 1 and fake.calls == 2
    assert (version.run_id, version.content_digest, version.finished_at) == ("a", "digest-a", FINISHED)


def test_change_during_read_retries_once_then_raises():
    runs, fn = _counting()
    with service.use_reads(FakeReads(["a", "b", "b", "b"])):
        value, version = provenance.read_consistently(fn)
    assert len(runs) == 2 and value == 2 and version.run_id == "b"

    runs, fn = _counting()
    with service.use_reads(FakeReads(["a", "b", "c", "d"])), pytest.raises(DataChanged):
        provenance.read_consistently(fn)
    assert len(runs) == 2


def test_function_error_with_unchanged_version_propagates():
    def boom():
        raise ValueError("boom")
    fake = FakeReads(["a", "a"])
    with service.use_reads(fake), pytest.raises(ValueError):
        provenance.read_consistently(boom)
    assert fake.calls == 2  # the version is read again after the error


def test_function_error_with_changed_version_reruns():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise LookupError("data moved")
        return "ok"
    with service.use_reads(FakeReads(["a", "b", "b", "b"])):
        value, version = provenance.read_consistently(flaky)
    assert value == "ok" and len(calls) == 2 and version.run_id == "b"


def test_function_error_with_changing_version_twice_raises_data_changed():
    calls = []

    def boom():
        calls.append(1)
        raise LookupError("data moved")
    with service.use_reads(FakeReads(["a", "b", "b", "c"])), pytest.raises(DataChanged):
        provenance.read_consistently(boom)
    assert len(calls) == 2


def test_error_on_rerun_with_stable_version_propagates():
    calls = []

    def boom():
        calls.append(1)
        raise LookupError("real bug")
    with service.use_reads(FakeReads(["a", "b", "b", "b"])), pytest.raises(LookupError):
        provenance.read_consistently(boom)
    assert len(calls) == 2


@pytest.mark.parametrize("count,rows,aggregated", [
    (0, 0, True), (1, 1, False), (MAX_LISTED_ROWS, MAX_LISTED_ROWS, False), (MAX_LISTED_ROWS + 1, 0, True),
])
def test_count_source_rule(count, rows, aggregated):
    source = provenance.count_source("lots", "lot_id", list(range(count)), "state_code = 3")
    assert len(source.rows) == rows
    if aggregated:
        assert source.aggregate is not None
        assert (source.aggregate.count, source.aggregate.table, source.aggregate.filter) == (
            count, "lots", "state_code = 3")
    else:
        assert source.aggregate is None
        assert [r.value for r in source.rows] == [str(i) for i in range(count)]
        assert all((r.table, r.column) == ("lots", "lot_id") for r in source.rows)


def test_row_ref_and_aggregate():
    ref = provenance.row_ref("zones", "code", 12)
    assert (ref.table, ref.column, ref.value) == ("zones", "code", "12")
    agg = provenance.aggregate("zone_services", "zone_code = 12", 4)
    assert agg.rows == [] and agg.aggregate.count == 4


def test_seams_restore_on_exit():
    original_reads = service.reads()
    fake = FakeReads([])
    with service.use_reads(fake):
        assert service.reads() is fake
    assert service.reads() is original_reads
    with pytest.raises(RuntimeError), service.use_reads(fake):
        raise RuntimeError("inside")
    assert service.reads() is original_reads

    cfg, ref = service.config()
    other_cfg, other_ref = cfg.model_copy(), ref.model_copy(update={"status": "confirmed"})
    with service.use_config(other_cfg, other_ref):
        assert service.config() == (other_cfg, other_ref)
    assert service.config() == (cfg, ref)
    with pytest.raises(RuntimeError), service.use_config(other_cfg, other_ref):
        raise RuntimeError("inside")
    assert service.config() == (cfg, ref)


def test_config_is_loaded_once(monkeypatch):
    first = service.config()
    monkeypatch.setattr(cfgmod, "load_config", lambda *a, **k: pytest.fail("loaded twice"))
    assert service.config() is first


def test_default_reads_is_the_data_contract():
    from modules.dalila_data import contract
    assert service.reads() is contract


@REAL
def test_real_import_helper_reports_or_skips():
    report = require_real_import()
    assert report.run_id and report.content_sha256
