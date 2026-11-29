"""The command line `python -m modules.dalila_data`: exit codes, lock, cleanup, output, and the consumer helper."""
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import text

from kernel import migrations
from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.dalila_data import __main__ as cli
from modules.dalila_data import build, contract
from modules.dalila_data.build import content_digest
from modules.dalila_data.staging import STAGING_SCHEMA
from modules.dalila_data.synthetic import SENTINEL, load_synthetic_staging

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not db_available(), reason="PostgreSQL not reachable")]

PLATFORM_DIR = Path(__file__).resolve().parents[3]
HUGE_ID = "98765432109876543210987"  # beyond bigint; the PostgreSQL error text quotes it
LOCK_SQL = "hashtext('dalila_data.import')"


@pytest.fixture(scope="module")
def url():
    with temporary_database() as database_url:
        engine = guarded_engine(database_url)
        try:
            migrations.upgrade(engine=engine)
        finally:
            engine.dispose()
        yield database_url


@pytest.fixture
def engine(url):
    eng = guarded_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def _scalar(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def _staging_exists(engine) -> bool:
    return _scalar(engine, "SELECT to_regnamespace(:s) IS NOT NULL", s=STAGING_SCHEMA)


def _state(engine):
    """Everything the Dalila tables hold: typed tables' digest, plus the run and issue tables."""
    with engine.connect() as conn:
        runs = conn.execute(text("SELECT run_id FROM dalila_data.import_runs ORDER BY run_id")).scalars().all()
        issues = conn.execute(text("SELECT * FROM dalila_data.import_issues ORDER BY run_id, seq")).all()
        return content_digest(conn), runs, [tuple(r) for r in issues]


def _forget_source_runs(engine):
    """Earlier tests import with --source-file; load_synthetic refuses a database that holds such a run."""
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM dalila_data.import_issues WHERE run_id IN "
                          "(SELECT run_id FROM dalila_data.import_runs WHERE source_sha256 IS NOT NULL)"))
        conn.execute(text("DELETE FROM dalila_data.import_runs WHERE source_sha256 IS NOT NULL"))


def _cli(args, url, capsys):
    capsys.readouterr()
    code = cli.main([*args, "--database-url", url])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_rebuild_then_contract_reads(url, engine, capsys):
    load_synthetic_staging(engine)
    code, out, err = _cli(["rebuild"], url, capsys)
    assert code == 0, err
    assert "rows zones 8" in out.splitlines() and "rows lots 12" in out.splitlines()
    assert any(line.startswith("issue zone_ref_collision ") for line in out.splitlines())
    assert out.splitlines()[-1].startswith("content ")
    with configured_database(url):
        assert [z.code for z in contract.list_zones()] == [1, 2, 3, 4, 5, 6, 7, 8]
        assert len(contract.list_lots()) == 12
    # the lock was released when the command returned
    with engine.connect() as conn:
        assert conn.execute(text(f"SELECT pg_try_advisory_lock({LOCK_SQL})")).scalar_one() is True
        conn.execute(text(f"SELECT pg_advisory_unlock({LOCK_SQL})"))


def test_cli_drops_staging_after_success_and_failure(url, engine, capsys):
    load_synthetic_staging(engine)
    assert _cli(["rebuild"], url, capsys)[0] == 0
    assert not _staging_exists(engine)

    load_synthetic_staging(engine)
    assert _cli(["rebuild", "--keep-staging"], url, capsys)[0] == 0
    assert _staging_exists(engine)

    before = _state(engine)
    with engine.begin() as conn:
        conn.execute(text(f'DELETE FROM "{STAGING_SCHEMA}".zones'))
    code, _out, err = _cli(["rebuild"], url, capsys)
    assert code == 1 and "rebuild failed: StagingError" in err
    assert not _staging_exists(engine)  # dropped after a failure too
    assert _state(engine) == before


def test_nonzero_exit_leaves_tables_unchanged(url, engine, capsys):
    """A failure of the database mid-write (exit 1) leaves every Dalila table as it was."""
    load_synthetic_staging(engine)
    assert _cli(["rebuild"], url, capsys)[0] == 0
    before = _state(engine)
    load_synthetic_staging(engine)
    with engine.begin() as conn:
        conn.execute(text(f'ALTER TABLE "{STAGING_SCHEMA}".chatbot_logs ALTER COLUMN id TYPE numeric USING id::numeric'))
        conn.execute(text(f'UPDATE "{STAGING_SCHEMA}".chatbot_logs SET id = {HUGE_ID}'))
    code, _out, err = _cli(["rebuild"], url, capsys)
    assert code == 1 and "rebuild failed:" in err
    assert _state(engine) == before


def test_required_value_unreadable_refuses_import(url, engine, capsys):
    """A required flag that cannot be read refuses the import; it is never turned into an empty value."""
    load_synthetic_staging(engine)
    assert _cli(["rebuild"], url, capsys)[0] == 0
    before = _state(engine)
    load_synthetic_staging(engine)
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE \"{STAGING_SCHEMA}\".zones SET zone_show = '7' WHERE code_zone = 1"))
    code, _out, err = _cli(["rebuild"], url, capsys)
    assert code == 1 and "StagingError" in err
    assert _state(engine) == before


def test_cli_output_never_contains_row_values(url, engine, capsys):
    outputs = []
    load_synthetic_staging(engine)
    outputs.append(_cli(["rebuild", "--source-file", __file__], url, capsys))
    outputs.append(_cli(["report"], url, capsys))
    outputs.append(_cli(["drop-staging"], url, capsys))

    load_synthetic_staging(engine)  # StagingError failure
    with engine.begin() as conn:
        conn.execute(text(f'DELETE FROM "{STAGING_SCHEMA}".lots'))
    outputs.append(_cli(["rebuild"], url, capsys))

    load_synthetic_staging(engine)  # database-level failure whose own error text quotes the value
    with engine.begin() as conn:
        conn.execute(text(f'ALTER TABLE "{STAGING_SCHEMA}".chatbot_logs ALTER COLUMN id TYPE numeric USING id::numeric'))
        conn.execute(text(f'UPDATE "{STAGING_SCHEMA}".chatbot_logs SET id = {HUGE_ID}'))
    with pytest.raises(Exception) as raised:
        build.rebuild(engine)
    assert HUGE_ID in str(raised.value)  # proves the case bites: the raw error would leak
    outputs.append(_cli(["rebuild"], url, capsys))
    assert outputs[-1][0] == 1

    password = url.split("@")[0].rsplit(":", 1)[-1]
    for code, out, err in outputs:
        for banned in (SENTINEL, HUGE_ID, "postgresql", password):
            assert banned not in out + err


def test_source_file_is_only_hashed(url, engine, tmp_path, capsys):
    dump = tmp_path / "dump.sql"
    dump.write_bytes(b"invented bytes\n")
    stat = dump.stat()
    load_synthetic_staging(engine)
    code, out, err = _cli(["rebuild", "--source-file", str(dump)], url, capsys)
    assert code == 0, err
    assert dump.read_bytes() == b"invented bytes\n"
    assert (dump.stat().st_mtime_ns, dump.stat().st_size) == (stat.st_mtime_ns, stat.st_size)
    assert _scalar(engine, "SELECT source_sha256 FROM dalila_data.import_runs ORDER BY finished_at DESC LIMIT 1") \
        == hashlib.sha256(b"invented bytes\n").hexdigest()


def test_unreadable_source_file_refuses_import(url, engine, tmp_path, capsys):
    load_synthetic_staging(engine)
    assert _cli(["rebuild"], url, capsys)[0] == 0
    before = _state(engine)
    load_synthetic_staging(engine)
    code, _out, err = _cli(["rebuild", "--source-file", str(tmp_path / "missing.sql")], url, capsys)
    assert code == 1 and "FileNotFoundError" in err
    assert _state(engine) == before


def test_report_prints_counts(url, engine, capsys):
    load_synthetic_staging(engine)
    _code, rebuilt, _err = _cli(["rebuild"], url, capsys)
    code, out, err = _cli(["report"], url, capsys)
    assert code == 0, err
    lines = out.splitlines()
    assert lines[0].startswith("run ") and lines[1].startswith("finished ") and lines[2].startswith("source ")
    assert lines[3:] == rebuilt.splitlines()  # same rows, issues and content lines as the rebuild printed


def test_report_without_import(capsys):
    with temporary_database() as fresh:
        eng = guarded_engine(fresh)
        try:
            migrations.upgrade(engine=eng)
        finally:
            eng.dispose()
        code, out, _err = _cli(["report"], fresh, capsys)
    assert (code, out.strip()) == (0, "no import yet")


def test_load_synthetic_for_consumers(url, engine):
    _forget_source_runs(engine)
    report = contract.load_synthetic(engine)
    assert report.rows["zones"] == 8 and report.rows["lots"] == 12
    assert not _staging_exists(engine)
    with configured_database(url):
        assert contract.last_import().run_id == report.run_id
        assert len(contract.list_zones()) == 8


def test_cli_refuses_while_import_lock_is_held(url, engine, capsys):
    load_synthetic_staging(engine)
    assert _cli(["rebuild", "--keep-staging"], url, capsys)[0] == 0
    before = _state(engine)
    holder = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    holder.execute(text(f"SELECT pg_advisory_lock({LOCK_SQL})"))
    outcome: dict[str, object] = {}

    def run(command):
        started = time.monotonic()
        outcome[command] = (_cli([command], url, capsys)[0], time.monotonic() - started)

    try:
        for command in ("rebuild", "drop-staging"):
            thread = threading.Thread(target=run, args=(command,), daemon=True)
            thread.start()
            thread.join(5)
            assert not thread.is_alive(), f"{command} waits for the lock"
            code, elapsed = outcome[command]
            assert code == 3 and elapsed < 2
            assert _staging_exists(engine)
            assert _state(engine) == before
    finally:
        holder.execute(text(f"SELECT pg_advisory_unlock({LOCK_SQL})"))
        holder.close()
        for thread in threading.enumerate():
            if thread is not threading.current_thread() and thread.daemon and thread.name.startswith("Thread-"):
                thread.join(10)
    # with the lock free the same command works
    assert _cli(["drop-staging"], url, capsys)[0] == 0
    assert not _staging_exists(engine)


def test_cleanup_failure_after_commit_exits_zero_with_warning(url, engine, capsys, monkeypatch):
    load_synthetic_staging(engine)
    before = _scalar(engine, "SELECT count(*) FROM dalila_data.import_runs")

    def boom(_engine):
        raise RuntimeError("cannot drop")

    monkeypatch.setattr(build, "drop_staging", boom)
    code, out, err = _cli(["rebuild"], url, capsys)
    assert code == 0
    assert "warning:" in err and "RuntimeError" in err
    assert _scalar(engine, "SELECT count(*) FROM dalila_data.import_runs") == before + 1
    assert _staging_exists(engine)
    with configured_database(url):
        assert len(contract.list_zones()) == 8
    monkeypatch.undo()
    assert _cli(["drop-staging"], url, capsys)[0] == 0
    assert not _staging_exists(engine)


def test_collisions_are_not_exposed_by_the_contract(url, engine):
    _forget_source_runs(engine)
    contract.load_synthetic(engine)
    with configured_database(url):
        assert contract.zone_indicators(7) is None
        assert 5 not in {lot.lot_id for lot in contract.list_lots(7)}
        assert 6 not in {lot.lot_id for lot in contract.list_lots(7)}
        for lot_id in (5, 6):
            lot = contract.get_lot(lot_id)
            assert lot is not None and lot.zone_code is None


@pytest.mark.parametrize("case", ["closed_port", "unmigrated", "migrated_without_import"])
def test_real_import_check_skips_cleanly(case):
    def run(database_url):
        env = {**os.environ, "DATABASE_URL": database_url, "AFI_TESTS_FORBID_SKIPS": "1"}
        return subprocess.run(
            [sys.executable, "-m", "pytest", "modules/dalila_data/tests/test_real_import.py", "-rs",
             "-p", "no:cacheprovider"],
            cwd=PLATFORM_DIR, env=env, capture_output=True, text=True, timeout=300,
        )

    if case == "closed_port":
        result = run("postgresql+psycopg://afi:afi_local@127.0.0.1:1/afi")
    else:
        with temporary_database() as fresh:
            if case == "migrated_without_import":
                eng = guarded_engine(fresh)
                try:
                    migrations.upgrade(engine=eng)
                finally:
                    eng.dispose()
            result = run(fresh)
    summary = result.stdout.strip().splitlines()[-1]
    assert result.returncode == 0, result.stdout[-2000:]
    assert "skipped" in summary and "passed" not in summary and "failed" not in summary and "error" not in summary


def _run_module(args, url):
    """Run the command in a child process; return the process with its stdout pipe already closed on our side."""
    env = {**os.environ, "PYTHONPATH": str(PLATFORM_DIR)}
    proc = subprocess.Popen(
        [sys.executable, "-m", "modules.dalila_data", *args, "--database-url", url],
        cwd=PLATFORM_DIR, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    proc.stdout.close()  # nobody reads the output
    proc.wait(timeout=120)
    proc.stderr_text = proc.stderr.read().decode()
    proc.stderr.close()
    return proc


def test_closed_output_pipe_after_commit_still_exits_zero(url, engine):
    load_synthetic_staging(engine)
    before = _scalar(engine, "SELECT count(*) FROM dalila_data.import_runs")
    proc = _run_module(["rebuild"], url)
    assert proc.returncode == 0, proc.stderr_text
    assert _scalar(engine, "SELECT count(*) FROM dalila_data.import_runs") == before + 1
    assert not _staging_exists(engine)


def test_failure_before_commit_with_closed_output_pipe_exits_one(url, engine):
    with engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {STAGING_SCHEMA} CASCADE"))
    before = _state(engine)
    proc = _run_module(["rebuild"], url)
    assert proc.returncode == 1, proc.stderr_text
    assert _state(engine) == before


def test_default_engine_path_releases_the_import_lock(url, engine, capsys):
    load_synthetic_staging(engine)
    other = guarded_engine(url)
    try:
        with configured_database(url):
            capsys.readouterr()
            assert cli.main(["rebuild", "--keep-staging"]) == 0
            # a different session can take the lock: the pooled connection did not keep it
            with other.connect().execution_options(isolation_level="AUTOCOMMIT") as probe:
                assert probe.execute(text(f"SELECT pg_try_advisory_lock({LOCK_SQL})")).scalar_one()
                probe.execute(text(f"SELECT pg_advisory_unlock({LOCK_SQL})"))
            assert _staging_exists(engine)
            assert cli.main(["drop-staging"]) == 0
            assert "another Dalila import" not in capsys.readouterr().err
    finally:
        other.dispose()
    assert not _staging_exists(engine)


def test_knowledge_pending_prints_redacted_only(url, engine, capsys):
    _forget_source_runs(engine)
    contract.load_synthetic(engine)
    raw_phone = "98 123 456"
    with engine.begin() as conn:
        conn.execute(text("UPDATE dalila_data.chatbot_knowledge SET reponse = :t WHERE id = 1"),
                     {"t": f"Appelez {raw_phone} ou {SENTINEL}"})
    code, out, err = _cli(["knowledge-pending"], url, capsys)
    assert code == 0, err
    assert raw_phone not in out + err and "[PHONE]" in out
    lines = out.splitlines()
    assert lines[0].startswith("CONFIDENTIAL")
    assert any(line.startswith("row 1 pending_review sha256=") and "removed=phone=1" in line for line in lines)
    assert "held inactive 1" in lines  # the inactive row is counted, never listed
    assert not any(line.startswith("row 2 ") for line in lines)

    code, out, err = _cli(["knowledge-pending", "--json"], url, capsys)
    assert code == 0, err
    payload = json.loads(out)
    assert payload["held"] == {"inactive": 1, "pending_review": 1}
    assert [p["id"] for p in payload["pending"]] == [1] and raw_phone not in out
    assert set(payload["pending"][0]) == {"id", "reason", "content_sha256", "removed", "question", "answer",
                                          "keywords"}


def test_knowledge_pending_fails_without_text_on_unmigrated_schema(capsys):
    with temporary_database() as fresh:
        code, out, err = _cli(["knowledge-pending"], fresh, capsys)
    assert code == 1 and out == "" and err.strip() == "knowledge-pending failed: RuntimeError"
