"""Docker-free checks of the Langfuse profile in docker-compose.yml (#20): LF1 to LF14 and the text rule LF21.

Each check returns a list of violations and is tried on the real file and on a mutated copy that must fail."""
import copy
import re
from pathlib import Path

import pytest

from ops_tests.test_compose import (
    DIGEST,
    LANGFUSE_SERVICES,
    PORT,
    REPO,
    SECRET_NAME,
    check_dependencies,
    check_environment_secrets,
    check_external_images,
    check_opt_in,
    check_ports,
    load_compose,
)

STORES = ["langfuse-postgres", "langfuse-clickhouse", "langfuse-redis", "langfuse-minio"]
DEFAULT_STACK = {"postgres", "redis", "fuseki", "migrate", "api", "worker", "voice", "web"}
SECRET_VARS = ("LANGFUSE_NEXTAUTH_SECRET", "LANGFUSE_SALT", "LANGFUSE_ENCRYPTION_KEY", "LANGFUSE_POSTGRES_PASSWORD",
               "LANGFUSE_CLICKHOUSE_PASSWORD", "LANGFUSE_MINIO_PASSWORD", "LANGFUSE_REDIS_AUTH")


@pytest.fixture(scope="module")
def compose() -> dict:
    return load_compose()


def mutated(change) -> dict:
    data = copy.deepcopy(load_compose())
    change(data)
    return data


def svc(compose, name):
    return compose["services"][name]


def env_of(service) -> dict:
    return {k: ("" if v is None else str(v)) for k, v in (service.get("environment") or {}).items()}


LANGFUSE_SECRET_NAME = re.compile(r"^(SALT|ENCRYPTION_KEY|REDIS_AUTH|\w*_AUTH)$")


# LF1 -------------------------------------------------------------------------------------------------------
def check_profile(compose) -> list[str]:
    return [f"{n}: profiles are not exactly [langfuse]" for n in LANGFUSE_SERVICES
            if svc(compose, n).get("profiles") != ["langfuse"]]


def test_lf1_every_langfuse_service_is_opt_in(compose):
    assert check_profile(compose) == [] and check_opt_in(compose) == []
    assert check_profile(mutated(lambda d: d["services"]["langfuse-minio"].pop("profiles")))


# LF2 -------------------------------------------------------------------------------------------------------
def test_lf2_images_are_pinned_by_digest(compose):
    assert check_external_images(compose) == []
    for n in LANGFUSE_SERVICES:
        assert DIGEST.search(svc(compose, n)["image"]), n
    assert check_external_images(mutated(lambda d: d["services"]["langfuse-web"].update(image="langfuse/langfuse:3")))


# LF3 -------------------------------------------------------------------------------------------------------
def check_no_literal_secret(compose) -> list[str]:
    problems = check_environment_secrets(compose)
    for n in LANGFUSE_SERVICES:
        for key, value in env_of(svc(compose, n)).items():
            if (SECRET_NAME.search(key) or LANGFUSE_SECRET_NAME.search(key)) and value and not value.startswith("${"):
                problems.append(f"{n}: {key} holds a literal value")
    return problems


def test_lf3_no_literal_secret_and_no_default(compose):
    assert check_no_literal_secret(compose) == []
    text = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    for var in SECRET_VARS:
        assert not re.search(rf"\$\{{{var}:-[^}}]", text), f"{var} has a default"
        assert f"${{{var}:-}}" in text, var
    assert check_no_literal_secret(mutated(lambda d: d["services"]["langfuse-web"]["environment"].update(
        SALT="afi_local")))
    assert check_no_literal_secret(mutated(lambda d: d["services"]["langfuse-minio"]["environment"].update(
        MINIO_ROOT_PASSWORD="${LANGFUSE_MINIO_PASSWORD:-afi_local}")))


# LF4 -------------------------------------------------------------------------------------------------------
def test_lf4_only_the_web_port_is_published_and_on_the_bind_address(compose):
    assert check_ports(compose) == []
    published = {n: svc(compose, n).get("ports") for n in LANGFUSE_SERVICES if svc(compose, n).get("ports")}
    assert list(published) == ["langfuse-web"]
    assert PORT.match(published["langfuse-web"][0]) and "127.0.0.1" in published["langfuse-web"][0]
    assert check_ports(mutated(lambda d: d["services"]["langfuse-web"].update(ports=["0.0.0.0:3100:3000"])))
    assert [n for n in STORES if svc(compose, n).get("ports")] == []


# LF5 -------------------------------------------------------------------------------------------------------
def check_volumes(compose) -> list[str]:
    problems = []
    for n in LANGFUSE_SERVICES:
        for volume in svc(compose, n).get("volumes") or []:
            source = volume.split(":", 1)[0]
            if source.startswith((".", "/", "$", "~")) or source not in (compose.get("volumes") or {}):
                problems.append(f"{n}: {volume} is not a named volume")
    return problems


def test_lf5_volumes_are_named(compose):
    assert check_volumes(compose) == []
    assert {"langfuse_pgdata", "langfuse_clickhousedata", "langfuse_miniodata"} <= set(compose["volumes"])
    assert check_volumes(mutated(lambda d: d["services"]["langfuse-minio"].update(volumes=["./data:/data"])))


# LF6 -------------------------------------------------------------------------------------------------------
def check_networks(compose) -> list[str]:
    problems = []
    if (compose["networks"].get("langfuse") or {}).get("internal") is not True:
        problems.append("langfuse: network is not internal")
    for n in STORES + ["langfuse-worker"]:
        if svc(compose, n).get("networks") != ["langfuse"]:
            problems.append(f"{n}: is not on the internal network langfuse only")
    if "semantic" in (svc(compose, "langfuse-web").get("networks") or []):
        problems.append("langfuse-web: is on the network semantic")
    if sorted(svc(compose, "langfuse-web").get("networks") or []) != ["default", "langfuse"]:
        problems.append("langfuse-web: must be on default (reached by the worker) and langfuse")
    return problems


def test_lf6_stores_sit_on_an_internal_network(compose):
    assert check_networks(compose) == []
    assert check_networks(mutated(lambda d: d["networks"]["langfuse"].pop("internal")))
    assert check_networks(mutated(lambda d: d["services"]["langfuse-postgres"].update(networks=["default"])))


# LF7 -------------------------------------------------------------------------------------------------------
def test_lf7_nothing_outside_the_group_depends_on_langfuse(compose):
    for name, spec in compose["services"].items():
        if name in LANGFUSE_SERVICES:
            continue
        assert not set(spec.get("depends_on") or {}) & set(LANGFUSE_SERVICES), name


# LF8 -------------------------------------------------------------------------------------------------------
def test_lf8_health_checks_and_conditions(compose):
    assert check_dependencies(compose) == []
    for n in LANGFUSE_SERVICES:
        health = svc(compose, n).get("healthcheck")
        assert health and not health.get("disable") and {"test", "interval", "timeout", "retries"} <= set(health), n
    assert set(svc(compose, "langfuse-web")["depends_on"]) == set(STORES)
    assert "langfuse-web" in svc(compose, "langfuse-worker")["depends_on"]  # web applies the migrations first
    assert check_dependencies(mutated(lambda d: d["services"]["langfuse-web"]["depends_on"][
        "langfuse-redis"].update(condition="service_started")))


# LF9 -------------------------------------------------------------------------------------------------------
def check_secrets_are_enforced(compose) -> list[str]:
    """A secret defaults to empty (Compose reads a variable even for a profile that is off), so each service
    that needs one must refuse to start while it is empty: a `:?` check in its entrypoint, or the image's own."""
    problems = []
    for n in ("langfuse-web", "langfuse-worker", "langfuse-clickhouse", "langfuse-redis"):
        entry = " ".join(svc(compose, n).get("entrypoint") or [])
        if ":?" not in entry:
            problems.append(f"{n}: nothing refuses an empty secret")
    entry = " ".join(svc(compose, "langfuse-web").get("entrypoint") or [])
    for var in ("NEXTAUTH_SECRET", "SALT", "ENCRYPTION_KEY", "REDIS_AUTH", "CLICKHOUSE_PASSWORD",
                "LANGFUSE_POSTGRES_PASSWORD"):
        if f"${{{var}:?" not in entry.replace("$$", "$"):
            problems.append(f"langfuse-web: {var} is not required")
    return problems


def test_lf9_every_secret_is_refused_when_empty(compose):
    assert check_secrets_are_enforced(compose) == []
    assert check_secrets_are_enforced(mutated(lambda d: d["services"]["langfuse-redis"].update(
        entrypoint=["redis-server", "--requirepass", "x"])))


# LF10 ------------------------------------------------------------------------------------------------------
def test_lf10_default_stack_is_unchanged(compose):
    no_profile = {n for n, s in compose["services"].items() if not s.get("profiles")}
    assert no_profile == DEFAULT_STACK
    assert not set(compose["services"]["jaeger"].get("depends_on") or {})
    assert svc(compose, "jaeger")["profiles"] == ["observability"]


# LF11 ------------------------------------------------------------------------------------------------------
def test_lf11_export_is_off_by_default_for_the_platform(compose):
    env = compose["x-platform"]["environment"]
    assert env["LANGFUSE_ENABLED"] == "${LANGFUSE_ENABLED:-false}"
    assert env["LANGFUSE_PUBLIC_KEY"] == "${LANGFUSE_PUBLIC_KEY:-}" and env["LANGFUSE_SECRET_KEY"] == "${LANGFUSE_SECRET_KEY:-}"
    assert env["LANGFUSE_HOST"] == "${LANGFUSE_HOST:-http://langfuse-web:3000}"


# LF12 ------------------------------------------------------------------------------------------------------
def test_lf12_env_example_has_empty_placeholders_only():
    text = (REPO / ".env.example").read_text(encoding="utf-8")
    for var in (*SECRET_VARS, "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        assert re.search(rf"^{var}=$", text, flags=re.M), f"{var} must be an empty placeholder"
    assert re.search(r"^LANGFUSE_ENABLED=false$", text, flags=re.M)
    assert not re.search(r"^LANGFUSE_\w*(SECRET|PASSWORD|KEY|SALT|AUTH)\w*=\S", text, flags=re.M)


# LF13 ------------------------------------------------------------------------------------------------------
def test_lf13_langfuse_sends_nothing_home(compose):
    for n in ("langfuse-web", "langfuse-worker"):
        assert env_of(svc(compose, n))["TELEMETRY_ENABLED"] == "false", n


# LF14 ------------------------------------------------------------------------------------------------------
def test_lf14_web_and_worker_listen_on_every_address(compose):
    # the servers otherwise bind the container name only and their loopback health check can never pass
    for n in ("langfuse-web", "langfuse-worker"):
        assert env_of(svc(compose, n))["HOSTNAME"] == "0.0.0.0", n


# LF21 ------------------------------------------------------------------------------------------------------
def down_v_violations(text: str) -> list[str]:
    """A `down -v` (or --volumes) that names the Langfuse profile or one of its volumes would wipe the traces on
    purpose; the application's own `docker compose down -v` stays, and is documented as wiping them too."""
    joined = re.sub(r"\\\n\s*", " ", text)
    problems = []
    for line in joined.splitlines():
        if re.search(r"\bdown\b", line) and re.search(r"(\s-\w*v\w*\b|\s--volumes\b)", line):
            if re.search(r"--profile[= ]+langfuse|langfuse_(pgdata|clickhousedata|miniodata)", line):
                problems.append(line.strip()[:100])
    return problems


def test_lf21_no_script_or_doc_wipes_langfuse_by_name():
    files = [REPO / "README.md", *sorted((REPO / "docs").rglob("*.md")), *sorted((REPO / "scripts").rglob("*")),
             *sorted((REPO / ".github").rglob("*.yml"))]
    for path in files:
        if path.is_file():
            assert down_v_violations(path.read_text(encoding="utf-8", errors="ignore")) == [], str(path)


def test_lf21_rule_accepts_the_application_reset_and_rejects_a_named_wipe():
    assert down_v_violations("docker compose down -v") == []
    assert down_v_violations("docker compose -p x --env-file .env.example down -v --remove-orphans") == []
    assert down_v_violations("docker compose --profile langfuse down -v")
    assert down_v_violations("docker compose --profile=langfuse down --volumes")
    assert down_v_violations("docker compose down -v --volumes langfuse_pgdata")
    assert down_v_violations("docker compose \\\n  --profile langfuse \\\n  down -v")
    assert down_v_violations("docker compose --profile langfuse up -d") == []
