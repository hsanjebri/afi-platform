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
IMPORT_COMPOSE = ROOT / "docker" / "dalila" / "import.compose.yml"
DUMP_SOURCE = "${DALILA_DUMP_FILE:-./data/dalila/afi.sql}"
MARIADB_IMAGE = "mariadb:10.11@sha256:e5fe75b2b9de0eb9f6f9a4d9c97272fb3a7480e389ccd487a786bab2a12cc0d7"
PGLOADER_IMAGE = "dimitri/pgloader:v3.6.7@sha256:d29ea680cf1aaaf7269690a922dd69167567b91b35e9c48a0b54a99cef96c0ed"
COMPOSE_FILES = ["-f", "docker-compose.yml", "-f", "docker/dalila/import.compose.yml"]
STAGE_A_SERVICES = ("dalila-mariadb", "dalila-pgloader", "dalila-import")

pytestmark = pytest.mark.dalila_dump


def _need(path: Path) -> Path:
    if not path.is_file():
        pytest.skip(f"{path.name} is absent (dalila_dump)")
    return path


def _main() -> dict:
    return yaml.safe_load(_need(COMPOSE).read_text())


def _services() -> dict:
    return yaml.safe_load(_need(IMPORT_COMPOSE).read_text())["services"]


def _host_volumes(services: dict) -> list[str]:
    return [
        v for s in services.values() for v in s.get("volumes", [])
        if v.startswith((".", "/", "$", "~"))
    ]


def test_main_compose_file_has_no_stage_a_service():
    main = _main()
    assert not [n for n in main["services"] if n.startswith("dalila")]
    volumes = [v for s in main["services"].values() for v in s.get("volumes", []) if isinstance(v, str)]
    assert not [v for v in volumes if "afi.sql" in v or "docker/dalila" in v]
    assert "docker/dalila" not in str(main.get("include", ""))
    assert "dalila" not in COMPOSE.read_text().lower()


def test_import_file_holds_exactly_the_three_services():
    file = yaml.safe_load(_need(IMPORT_COMPOSE).read_text())
    assert set(file) == {"services"}
    assert set(file["services"]) == set(STAGE_A_SERVICES)
    for name, service in file["services"].items():
        assert "profiles" not in service, name


def test_mariadb_is_throwaway():
    mariadb = _services()["dalila-mariadb"]
    assert mariadb["tmpfs"] == ["/var/lib/mysql"]
    assert "ports" not in mariadb and "expose" not in mariadb
    assert not [v for v in mariadb["volumes"] if "mysql" in v]
    assert "volumes" not in yaml.safe_load(IMPORT_COMPOSE.read_text())


def test_no_stage_a_port():
    for name, service in _services().items():
        assert "ports" not in service, name


def test_import_file_follows_the_stack_rules():
    services = _services()
    from ops_tests.test_compose import check_environment_secrets, check_external_images

    assert check_external_images({"services": services}) == []
    assert check_environment_secrets({"services": services}) == []
    assert services["dalila-mariadb"]["image"] == MARIADB_IMAGE
    assert services["dalila-pgloader"]["image"] == PGLOADER_IMAGE


def test_password_is_required_not_defaulted():
    services = _services()
    refs = [
        services["dalila-mariadb"]["environment"]["MARIADB_ROOT_PASSWORD"],
        services["dalila-pgloader"]["environment"]["DALILA_SOURCE_URL"],
    ]
    for ref in refs:
        assert "${DALILA_MARIADB_PASSWORD:?" in ref
        assert "DALILA_MARIADB_PASSWORD:-" not in ref
    assert "DALILA_MARIADB_PASSWORD:-" not in IMPORT_COMPOSE.read_text()


def test_only_the_dump_and_two_stage_a_files_are_mounted():
    services = _services()
    host = _host_volumes(services)
    sources = sorted(v.rsplit(":", 2)[0] for v in host)
    assert sources == sorted([
        DUMP_SOURCE, DUMP_SOURCE, "./docker/dalila/zz_ready.sql", "./docker/dalila/staging.load",
    ])
    assert all(v.endswith(":ro") for v in host), host
    for path in ("zz_ready.sql", "staging.load"):
        assert (ROOT / "docker" / "dalila" / path).is_file()


def test_dump_is_mounted_read_only():
    mounts = [v for s in _services().values() for v in s.get("volumes", []) if "afi.sql" in v]
    assert len(mounts) == 2  # MariaDB init and the import service
    assert all(v.endswith(":ro") for v in mounts), mounts


def test_dependencies_use_health_or_completion_conditions():
    services = _services()
    assert services["dalila-pgloader"]["depends_on"] == {
        "dalila-mariadb": {"condition": "service_healthy"},
        "postgres": {"condition": "service_healthy"},
        "migrate": {"condition": "service_completed_successfully"},
    }
    assert services["dalila-import"]["depends_on"] == {
        "dalila-pgloader": {"condition": "service_completed_successfully"},
    }
    main = _main()["services"]
    for service in services.values():
        for target, spec in service.get("depends_on", {}).items():
            if spec["condition"] == "service_healthy":
                health = (services.get(target) or main[target]).get("healthcheck")
                assert health and not health.get("disable"), target
    health = services["dalila-mariadb"]["healthcheck"]
    assert all(k in health for k in ("test", "interval", "timeout", "retries", "start_period"))
    for name in ("dalila-pgloader", "dalila-import"):
        assert services[name]["healthcheck"] == {"disable": True}, name
        assert services[name]["restart"] == "no", name
    assert services["dalila-import"]["command"][:4] == ["python", "-m", "modules.dalila_data", "rebuild"]
    assert services["dalila-pgloader"]["command"] == "pgloader /dalila/staging.load"


def test_import_service_matches_the_platform_anchor():
    anchor = _main()["x-platform"]
    imp = _services()["dalila-import"]
    assert imp["image"] == anchor["image"]
    assert imp["pull_policy"] == anchor["pull_policy"] == "never"
    assert imp["env_file"] == anchor["env_file"]
    assert imp["environment"] == {"DATABASE_URL": anchor["environment"]["DATABASE_URL"]}
    assert "build" not in imp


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
echo "${DALILA_MARIADB_PASSWORD+set} ${DALILA_MARIADB_PASSWORD}" >> "$STUB_DIR/passwords"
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
    dump = tmp_path / "dump.sql"
    dump.write_text("-- invented\n")
    dump.chmod(0o644)

    def run(**extra):
        env = {
            **os.environ,
            "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(tmpdir),
            "COMPOSE_PROJECT_NAME": "stubproject",
            "STUB_LOG": str(log),
            "STUB_DIR": str(tmp_path),
            "STUB_LOCK": str(lock),
            "DALILA_DUMP_FILE": str(dump),
            **{k: str(v) for k, v in extra.items()},
        }
        if "DALILA_MARIADB_PASSWORD" not in extra:
            env.pop("DALILA_MARIADB_PASSWORD", None)
        proc = subprocess.run(["sh", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
        calls = log.read_text().splitlines() if log.exists() else []
        return proc, calls

    run.lock = lock
    run.dump = dump
    run.passwords = lambda: (
        (tmp_path / "passwords").read_text().splitlines() if (tmp_path / "passwords").exists() else []
    )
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


# ---- every compose call, the password and the dump, through the stub ----


def _compose_calls(calls):
    return [c.split(" ", 1)[1] for c in calls if c.split(" ", 1)[1].startswith("compose")]


def test_script_passes_both_compose_files_to_every_call(harness):
    proc, calls = harness()
    assert proc.returncode == 0, proc.stderr
    assert len(calls) >= 6
    prefix = " ".join(["compose", *COMPOSE_FILES]) + " "
    assert len(_compose_calls(calls)) == len(calls)
    assert all(c.split(" ", 1)[1].startswith(prefix) for c in calls), calls
    assert not any("--profile" in c for c in calls)


def test_script_builds_the_image_through_api(harness):
    proc, calls = harness()
    assert proc.returncode == 0, proc.stderr
    builds = [c for c in calls if " build " in c]
    assert len(builds) == 1 and builds[0].endswith(" build api")
    assert not any("build dalila" in c for c in calls)


def test_script_generates_a_password_when_unset(harness):
    proc, calls = harness()
    assert proc.returncode == 0, proc.stderr
    first = harness.passwords()
    assert len(first) == len(calls)
    values = {line.split(" ", 1)[1] for line in first}
    assert len(values) == 1
    password = values.pop()
    assert len(password) == 32 and all(c in "0123456789abcdef" for c in password)
    leaked = password in proc.stdout or password in proc.stderr
    assert not leaked

    proc2, _ = harness()
    assert proc2.returncode == 0, proc2.stderr
    second = {line.split(" ", 1)[1] for line in harness.passwords()[len(first):]}
    assert len(second) == 1 and second != {password}


def test_script_keeps_a_given_password(harness):
    proc, calls = harness(DALILA_MARIADB_PASSWORD="Given123abc")
    assert proc.returncode == 0, proc.stderr
    lines = harness.passwords()
    assert len(lines) == len(calls)
    assert set(lines) == {"set Given123abc"}
    assert "Given123abc" not in proc.stdout + proc.stderr


def test_script_refuses_a_password_with_other_characters(harness):
    for bad in ("with space", "a@b", "x/y:z", "p%40"):
        proc, calls = harness(DALILA_MARIADB_PASSWORD=bad)
        assert proc.returncode == 1
        assert "letters and digits only" in proc.stderr
        assert calls == []
        assert not harness.lock.exists()
        leaked = bad in proc.stdout + proc.stderr
        assert not leaked


def test_script_refuses_an_unreadable_dump(harness):
    harness.dump.chmod(0o600)
    proc, calls = harness()
    assert proc.returncode == 1
    assert "chmod o+r" in proc.stderr and "uid 10001" in proc.stderr
    assert calls == []
    assert not harness.lock.exists()

    harness.dump.chmod(0o644)
    proc, calls = harness()
    assert proc.returncode == 0, proc.stderr
    assert calls


def test_script_refuses_a_missing_dump(harness):
    harness.dump.unlink()
    proc, calls = harness()
    assert proc.returncode == 1
    assert "dump not found" in proc.stderr
    assert calls == []
    assert not harness.lock.exists()


def test_script_checks_the_dump_before_the_lock(harness):
    harness.dump.chmod(0o600)
    harness.lock.mkdir()
    proc, calls = harness()
    assert proc.returncode == 1 and "chmod o+r" in proc.stderr
    assert calls == []
