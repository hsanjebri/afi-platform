import os
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

from modules.dalila_data.staging import STAGING_SCHEMA

ROOT = Path(__file__).resolve().parents[4]
COMPOSE = ROOT / "docker-compose.yml"
LOAD_FILE = ROOT / "docker" / "dalila" / "staging.load"
READY_FILE = ROOT / "docker" / "dalila" / "zz_ready.sql"
SCRIPT = ROOT / "docker" / "dalila" / "rebuild.sh"
PROFILE = "dalila-import"
STAGE_A_SERVICES = ("dalila-mariadb", "dalila-pgloader", "dalila-import")

pytestmark = pytest.mark.dalila_dump


def _need(path: Path) -> Path:
    if not path.is_file():
        pytest.skip(f"{path.name} is absent (dalila_dump)")
    return path


def _services() -> dict:
    return yaml.safe_load(_need(COMPOSE).read_text())["services"]


def test_stage_a_services_are_profiled_and_throwaway():
    services = _services()
    for name in STAGE_A_SERVICES:
        assert services[name]["profiles"] == [PROFILE], name
    assert "/var/lib/mysql" in services["dalila-mariadb"]["tmpfs"]
    assert "ports" not in services["dalila-mariadb"]
    for name, service in services.items():
        if name not in STAGE_A_SERVICES:
            assert "profiles" not in service, f"{name} gained a profile"
    assert {"postgres", "redis", "migrate", "api", "worker"} <= set(services)


def test_dump_is_mounted_read_only():
    mounts = [v for s in _services().values() for v in s.get("volumes", []) if "afi.sql" in v]
    assert len(mounts) == 2  # MariaDB init and the import service
    assert all(v.endswith(":ro") for v in mounts), mounts


def test_import_waits_for_pgloader_and_pgloader_for_mariadb():
    services = _services()
    assert services["dalila-pgloader"]["depends_on"] == {
        "dalila-mariadb": {"condition": "service_healthy"},
        "postgres": {"condition": "service_healthy"},
        "migrate": {"condition": "service_completed_successfully"},
    }
    assert services["dalila-import"]["depends_on"] == {
        "dalila-pgloader": {"condition": "service_completed_successfully"},
    }
    assert services["dalila-import"]["command"].startswith("python -m modules.dalila_data rebuild")
    assert services["dalila-pgloader"]["command"] == "pgloader /dalila/staging.load"


def test_load_file_targets_staging_and_stops_on_error():
    text = _need(LOAD_FILE).read_text()
    assert "on error stop" in text
    assert f"RENAME TO '{STAGING_SCHEMA}'" in text
    drop = f"DROP SCHEMA IF EXISTS {STAGING_SCHEMA}"
    assert drop in text and text.index("BEFORE LOAD") < text.index(drop)
    assert "CAST type tinyint to smallint" in text
    assert STAGING_SCHEMA in text
    assert "dalila_ready" in _need(READY_FILE).read_text()


# ---- script behaviour, with a stub docker on PATH ----

STUB = """#!/bin/sh
# records "lock=<0|1> <args>"; status chosen by the call pattern
if [ -d "$STUB_LOCK" ]; then l=1; else l=0; fi
echo "lock=$l $*" >> "$STUB_LOG"
case "$*" in
  *drop-staging*)
    n=$(cat "$STUB_DIR/drops" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "$STUB_DIR/drops"
    if [ "$n" -gt 1 ]; then exit "${STUB_CLEANUP_STATUS:-0}"; fi
    exit "${STUB_DROP_STATUS:-0}" ;;
  *"rm --stop"*) exit "${STUB_CLEANUP_STATUS:-0}" ;;
  *"run --rm dalila-import")
    cat "$STUB_LOCK/pid" > "$STUB_DIR/pid_in_lock"; echo "$PPID" > "$STUB_DIR/script_pid"
    exit "${STUB_IMPORT_STATUS:-0}" ;;
esac
exit 0
"""


@pytest.fixture
def harness(tmp_path):
    _need(SCRIPT)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    docker = bindir / "docker"
    docker.write_text(STUB)
    docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
    tmpdir = tmp_path / "tmp"
    tmpdir.mkdir()
    log = tmp_path / "docker.log"
    lock = tmpdir / "afi-dalila-import-stubproject.lock"

    def run(**extra):
        env = {
            **os.environ,
            "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(tmpdir),
            "COMPOSE_PROJECT_NAME": "stubproject",
            "STUB_LOG": str(log),
            "STUB_DIR": str(tmp_path),
            "STUB_LOCK": str(lock),
            **{k: str(v) for k, v in extra.items()},
        }
        proc = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
        calls = log.read_text().splitlines() if log.exists() else []
        return proc, calls

    run.lock = lock
    return run


def test_script_refuses_when_locked_and_touches_nothing(harness):
    harness.lock.mkdir()
    proc, calls = harness()
    assert proc.returncode == 3
    assert str(harness.lock) in proc.stderr
    assert "another Dalila import is running" in proc.stderr
    assert "stale: remove" in proc.stderr  # no pid file: not alive
    assert calls == []
    assert harness.lock.is_dir()


def test_script_holds_lock_for_its_whole_life(harness):
    proc, calls = harness()
    assert proc.returncode == 0, proc.stderr
    assert len(calls) >= 6
    assert all(c.startswith("lock=1 ") for c in calls), calls
    assert not harness.lock.exists()


def test_script_drops_leftover_staging_before_stage_a(harness):
    proc, calls = harness()
    assert proc.returncode == 0, proc.stderr
    drops = [i for i, c in enumerate(calls) if "drop-staging" in c]
    imports = [i for i, c in enumerate(calls) if c.endswith("run --rm dalila-import")]
    assert len(imports) == 1 and len(drops) == 2
    assert drops[0] < imports[0] < drops[1]
    assert not any("dalila-mariadb" in c or "dalila-pgloader" in c for c in calls[: imports[0]])


def test_script_exit_follows_import_not_cleanup(harness):
    proc, calls = harness(STUB_IMPORT_STATUS=0, STUB_CLEANUP_STATUS=1)
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr.count("warning:") == 2
    assert any("rm --stop" in c for c in calls) and calls[-1].count("drop-staging") == 1
    assert not harness.lock.exists()

    proc, calls = harness(STUB_IMPORT_STATUS=1, STUB_CLEANUP_STATUS=0)
    assert proc.returncode == 1
    assert any("rm --stop" in c for c in calls) and calls[-1].count("drop-staging") == 1
    assert not harness.lock.exists()

    proc, calls = harness(STUB_IMPORT_STATUS=1, STUB_CLEANUP_STATUS=1)
    assert proc.returncode == 1
    assert not harness.lock.exists()


def test_script_failing_before_stage_a_still_cleans_and_releases(harness):
    proc, calls = harness(STUB_DROP_STATUS=1)
    assert proc.returncode == 1
    assert not any(c.endswith("run --rm dalila-import") for c in calls)
    assert any("rm --stop" in c for c in calls)
    assert not harness.lock.exists()


def _dead_pid() -> int:
    child = subprocess.Popen(["true"])
    child.wait()
    return child.pid


def test_script_refusal_names_a_live_holder_and_is_not_stale(harness):
    holder = subprocess.Popen(["sleep", "30"])
    try:
        harness.lock.mkdir()
        (harness.lock / "pid").write_text(f"{holder.pid}\n")
        proc, calls = harness()
    finally:
        holder.kill()
        holder.wait()
    assert proc.returncode == 3 and calls == []
    assert f"pid {holder.pid}" in proc.stderr
    assert "stale" not in proc.stderr


def test_script_refusal_calls_a_dead_holder_stale(harness):
    dead = _dead_pid()
    harness.lock.mkdir()
    (harness.lock / "pid").write_text(f"{dead}\n")
    proc, calls = harness()
    assert proc.returncode == 3 and calls == []
    assert f"pid {dead}" in proc.stderr
    assert "stale: remove" in proc.stderr


def test_script_writes_its_own_pid_into_the_lock(harness, tmp_path):
    proc, _calls = harness()
    assert proc.returncode == 0, proc.stderr
    written = (tmp_path / "pid_in_lock").read_text().strip()
    assert written.isdigit() and written == (tmp_path / "script_pid").read_text().strip()
