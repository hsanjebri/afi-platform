"""Docker-free checks of docker-compose.yml. Each checker returns a list of violations; it is tested on a
bad fixture (a modified copy of the real file, in memory) and on the real file."""

import copy
import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO / "docker-compose.yml"

LONG_RUNNING = ["postgres", "redis", "fuseki", "api", "worker", "voice", "web"]
ONE_SHOT = ["migrate", "load"]
LANGFUSE_SERVICES = ["langfuse-web", "langfuse-worker", "langfuse-postgres", "langfuse-clickhouse", "langfuse-redis",
                     "langfuse-minio"]
OPT_IN = {"jaeger": ["observability"], **{name: ["langfuse"] for name in LANGFUSE_SERVICES}}
JAEGER_IMAGE = "docker.io/jaegertracing/jaeger:2.1.0@sha256:778b0f45d1cb4f94abcfdb86e5ad83155e16c0bce86d5fc2b6bb1cbd5b7386bc"
HEALTH_KEYS = ("test", "interval", "timeout", "retries", "start_period")
TAG = "${AFI_IMAGE_TAG:-dev}"
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|API_KEY|PRIVATE", re.IGNORECASE)
DEFAULT_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):-([^}]*)\}")
PORT = re.compile(r"^\$\{AFI_BIND_ADDRESS:-127\.0\.0\.1\}:\$\{([A-Z_]+_HOST_PORT):-(\d+)\}:(\d+)$")
PLATFORM_IMAGE = "afi-platform:" + TAG
WORKER_MIN_TIMEOUT_S = 12


def load_compose(text: str | None = None) -> dict:
    return yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8") if text is None else text)


@pytest.fixture(scope="module")
def compose() -> dict:
    return load_compose()


def seconds(value: str) -> float:
    total = 0.0
    for number, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h)", str(value)):
        total += float(number) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
    return total


def services(compose: dict) -> dict:
    return compose["services"]


# --- checkers ---------------------------------------------------------------------------------------------

def check_healthchecks(compose: dict) -> list[str]:
    problems = []
    for name in LONG_RUNNING:
        health = services(compose).get(name, {}).get("healthcheck")
        if not isinstance(health, dict) or health.get("disable"):
            problems.append(f"{name}: no health check")
            continue
        for key in HEALTH_KEYS:
            if key not in health:
                problems.append(f"{name}: health check lacks {key}")
    return problems


def check_one_shot(compose: dict) -> list[str]:
    problems = []
    for name in ONE_SHOT:
        service = services(compose).get(name, {})
        if (service.get("healthcheck") or {}).get("disable") is not True:
            problems.append(f"{name}: inherited health check not disabled")
        if service.get("restart") != "no":
            problems.append(f"{name}: restart is not \"no\"")
        if service.get("ports"):
            problems.append(f"{name}: publishes ports")
    for name, service in services(compose).items():
        if name not in ONE_SHOT and name not in LONG_RUNNING and name not in OPT_IN:
            problems.append(f"{name}: unknown service")
        if name in LONG_RUNNING and (service.get("healthcheck") or {}).get("disable"):
            problems.append(f"{name}: long-running service disables its check")
    return problems


def check_image_tags(compose: dict) -> list[str]:
    problems = []
    for name, service in services(compose).items():
        image = service.get("image", "")
        if image.startswith("afi-") and not image.endswith(":" + TAG):
            problems.append(f"{name}: {image} does not use {TAG}")
        if "build" in service and not image.startswith("afi-"):
            problems.append(f"{name}: builds an image that is not named afi-*")
    return problems


def check_one_builder_per_image(compose: dict) -> list[str]:
    problems = []
    builders: dict[str, list[str]] = {}
    for name, service in services(compose).items():
        image = service.get("image", "")
        if "build" in service:
            builders.setdefault(image, []).append(name)
        elif image.startswith("afi-") and service.get("pull_policy") != "never":
            problems.append(f"{name}: uses {image} without building it and without pull_policy: never")
    for image in (PLATFORM_IMAGE, "afi-postgres:" + TAG, "afi-web:" + TAG):
        if len(builders.get(image, [])) != 1:
            problems.append(f"{image}: built by {builders.get(image, [])}, expected exactly one service")
    return problems


def check_external_images(compose: dict) -> list[str]:
    problems = []
    for name, service in services(compose).items():
        image = service.get("image", "")
        if image and not image.startswith("afi-") and not DIGEST.search(image):
            problems.append(f"{name}: {image} is not pinned by digest")
    return problems


def check_environment_secrets(compose: dict) -> list[str]:
    problems = []
    for name, service in services(compose).items():
        environment = service.get("environment") or {}
        if isinstance(environment, list):
            environment = dict(item.split("=", 1) for item in environment)
        for key, value in environment.items():
            value = "" if value is None else str(value)
            if SECRET_NAME.search(key) and value and not value.startswith("${"):
                problems.append(f"{name}: {key} holds a literal value")
            for var, default in DEFAULT_REF.findall(value):
                if SECRET_NAME.search(var) and default and not (var == "POSTGRES_PASSWORD" and default == "afi_local"):
                    problems.append(f"{name}: {key} has a literal default for {var}")
    return problems


def check_ports(compose: dict) -> list[str]:
    problems = []
    for name, service in services(compose).items():
        ports = service.get("ports") or []
        if name in ("fuseki", "worker", "voice", "migrate", "load") and ports:
            problems.append(f"{name}: publishes a port")
        for port in ports:
            if not PORT.match(str(port)):
                problems.append(f"{name}: port {port} does not bind ${{AFI_BIND_ADDRESS:-127.0.0.1}}")
    return problems


def check_host_mounts(compose: dict) -> list[str]:
    problems = []
    for name, service in services(compose).items():
        for volume in service.get("volumes") or []:
            source = (re.match(r"^(\$\{[^}]*\}|[^:]*)", volume).group(1) if isinstance(volume, str)
                      else str(volume.get("source", "")))
            is_host_path = source.startswith((".", "/", "$", "~")) or (isinstance(volume, dict) and volume.get("type") == "bind")
            if not is_host_path:
                continue
            if name != "load":
                problems.append(f"{name}: mounts a host path ({source})")
            elif not (isinstance(volume, str) and volume.endswith(":ro") and source == "${AFI_DATA_DIR:-./data/rassed}"):
                problems.append("load: its mount is not the read-only data folder")
    return problems


def check_dependencies(compose: dict) -> list[str]:
    problems = []
    for name, service in services(compose).items():
        depends = service.get("depends_on") or {}
        if isinstance(depends, list):
            problems.append(f"{name}: depends_on without conditions")
            continue
        for target, spec in depends.items():
            condition = (spec or {}).get("condition")
            expected = "service_completed_successfully" if target in ONE_SHOT else "service_healthy"
            if condition != expected:
                problems.append(f"{name}: depends on {target} with {condition}, expected {expected}")
            if expected == "service_healthy" and (services(compose)[target].get("healthcheck") or {}).get("disable"):
                problems.append(f"{name}: waits for {target}, which has no health check")
    return problems


def check_worker_timeout(compose: dict) -> list[str]:
    timeout = seconds(services(compose)["worker"]["healthcheck"]["timeout"])
    if timeout < WORKER_MIN_TIMEOUT_S:
        return [f"worker: health check timeout is {timeout:g} s, below {WORKER_MIN_TIMEOUT_S} s"]
    return []


def check_load(compose: dict) -> list[str]:
    load = services(compose)["load"]
    problems = []
    if load.get("entrypoint") != ["python", "-m", "app.load_data"]:
        problems.append("load: entrypoint is not the loader")
    if "tools" not in (load.get("profiles") or []):
        problems.append("load: not in the tools profile")
    if load.get("command") not in ([], None):
        problems.append("load: command is not empty, so arguments would not append to the entrypoint")
    for name, service in services(compose).items():
        if name != "load" and name not in OPT_IN and service.get("profiles"):
            problems.append(f"{name}: has a profile")
    return problems


def check_opt_in(compose: dict) -> list[str]:
    problems = []
    for name, profiles in OPT_IN.items():
        service = services(compose).get(name)
        if service is None:
            problems.append(f"{name}: missing")
            continue
        if service.get("profiles") != profiles:
            problems.append(f"{name}: profiles are not exactly {profiles}")
        if name == "jaeger" and service.get("image") != JAEGER_IMAGE:
            problems.append("jaeger: image is not the pinned jaeger 2.1.0")
        for other, spec in services(compose).items():
            depends = spec.get("depends_on") or {}
            # a member of the same opt-in group may depend on its siblings; nothing else may
            if name in depends and OPT_IN.get(other) != profiles:
                problems.append(f"{other}: depends on the opt-in service {name}")
    return problems


def check_no_build_args(compose: dict) -> list[str]:
    return [f"{n}: build args" for n, s in services(compose).items() if isinstance(s.get("build"), dict) and s["build"].get("args")]


def check_env_files(compose: dict) -> list[str]:
    problems = []
    for name in ("web", "fuseki", "postgres", "redis"):
        if "env_file" in services(compose)[name]:
            problems.append(f"{name}: has an env_file")
    for name in ("migrate", "api", "worker", "voice", "load"):
        files = services(compose)[name].get("env_file")
        ok = (isinstance(files, list) and len(files) == 1 and isinstance(files[0], dict)
              and files[0].get("path") == "${AFI_ENV_FILE:-.env}" and files[0].get("required") is False)
        if not ok:
            problems.append(f"{name}: env_file is not the optional ${{AFI_ENV_FILE:-.env}}")
    return problems


def check_postgres_health(compose: dict) -> list[str]:
    test = " ".join(services(compose)["postgres"]["healthcheck"]["test"])
    return [] if "pg_isready" in test and "-h 127.0.0.1" in test else ["postgres: health check is not pg_isready over TCP"]


def check_fuseki(compose: dict) -> list[str]:
    fuseki = services(compose)["fuseki"]
    problems = []
    password = (fuseki.get("environment") or {}).get("FUSEKI_ADMIN_PASSWORD", "")
    if password != "${FUSEKI_ADMIN_PASSWORD:-}":
        problems.append("fuseki: admin password is not a variable with an empty default")
    if "fusekidata:/fuseki-base" not in (fuseki.get("volumes") or []) or "fusekidata" not in compose["volumes"]:
        problems.append("fuseki: data is not on the named volume fusekidata")
    return problems


def check_networks(compose: dict) -> list[str]:
    problems = []
    networks = {name: list(service.get("networks") or ["default"]) for name, service in services(compose).items()}
    if networks.get("fuseki") != ["semantic"]:
        problems.append("fuseki: is not on the network semantic only")
    if not ((compose.get("networks") or {}).get("semantic") or {}).get("internal") is True:
        problems.append("semantic: network is not internal")
    for name in ("web", "postgres", "redis"):
        if "semantic" in networks.get(name, []):
            problems.append(f"{name}: is on the network semantic")
    for name, service in services(compose).items():
        if service.get("image") == PLATFORM_IMAGE and not {"default", "semantic"} <= set(networks[name]):
            problems.append(f"{name}: platform service is not on default and semantic")
    if "ENABLE_UPDATE" in (services(compose)["fuseki"].get("environment") or {}):
        problems.append("fuseki: environment sets ENABLE_UPDATE")
    return problems


def check_ci_defaults(compose: dict) -> list[str]:
    found = {}
    for service in services(compose).values():
        for port in service.get("ports") or []:
            match = PORT.match(str(port))
            if match:
                found[match.group(1)] = match.group(2)
    expected = {"POSTGRES_HOST_PORT": "5433", "REDIS_HOST_PORT": "6379", "API_HOST_PORT": "8000", "WEB_HOST_PORT": "3000"}
    return [f"{k}: default {found.get(k)}, expected {v}" for k, v in expected.items() if found.get(k) != v]


# --- tests: the real file ----------------------------------------------------------------------------------

def test_compose_file_parses(compose):
    assert set(services(compose)) == set(LONG_RUNNING + ONE_SHOT + list(OPT_IN))


def test_long_running_services_have_full_healthchecks(compose):
    assert check_healthchecks(compose) == []


def test_one_shot_services_are_migrate_and_load_only(compose):
    assert check_one_shot(compose) == []


def test_built_images_use_the_tag_variable(compose):
    assert check_image_tags(compose) == []


def test_each_image_is_built_by_one_service(compose):
    assert check_one_builder_per_image(compose) == []


def test_external_images_pinned_by_digest(compose):
    assert check_external_images(compose) == []
    assert {services(compose)[n]["image"].split(":")[0] for n in ("redis", "fuseki")} == {"redis", "secoresearch/fuseki"}


def test_published_ports_bind_the_variable_address(compose):
    assert check_ports(compose) == []


def test_no_literal_secret_in_environment(compose):
    assert check_environment_secrets(compose) == []


def test_no_build_args(compose):
    assert check_no_build_args(compose) == []


def test_only_load_mounts_a_host_path_read_only(compose):
    assert check_host_mounts(compose) == []
    assert any(v.endswith(":/srv/afi-data:ro") for v in services(compose)["load"]["volumes"])


def test_web_and_fuseki_get_no_env_file(compose):
    assert check_env_files(compose) == []


def test_platform_env_file_is_optional_and_variable(compose):
    assert check_env_files(compose) == []


def test_postgres_health_is_tcp(compose):
    assert check_postgres_health(compose) == []


def test_fuseki_password_never_literal_and_volume_named(compose):
    assert check_fuseki(compose) == []


def test_load_has_loader_entrypoint_and_tools_profile(compose):
    assert check_load(compose) == []


def test_dependencies_use_health_or_completion_conditions(compose):
    assert check_dependencies(compose) == []


def test_ci_defaults_kept(compose):
    assert check_ci_defaults(compose) == []


def test_worker_health_timeout_covers_the_worst_case(compose):
    assert check_worker_timeout(compose) == []


# --- tests: bad fixtures (in-memory modifications of the real file) -----------------------------------------

def mutated(change) -> dict:
    data = copy.deepcopy(load_compose())
    change(data)
    return data


def test_healthcheck_checker_rejects_a_missing_key_and_a_missing_check():
    assert check_healthchecks(mutated(lambda d: d["services"]["api"]["healthcheck"].pop("start_period")))
    assert check_healthchecks(mutated(lambda d: d["services"]["web"].pop("healthcheck")))


def test_one_shot_checker_rejects_an_inherited_check_and_ports():
    assert check_one_shot(mutated(lambda d: d["services"]["migrate"].pop("healthcheck")))
    assert check_one_shot(mutated(lambda d: d["services"]["load"].update(ports=["1:1"])))


def test_tag_checker_rejects_a_fixed_tag():
    assert check_image_tags(mutated(lambda d: d["services"]["web"].update(image="afi-web:dev")))


def test_builder_checker_rejects_two_builders_and_a_missing_pull_policy():
    def two(d):
        d["services"]["worker"]["build"] = {"context": "."}
    assert check_one_builder_per_image(mutated(two))
    assert check_one_builder_per_image(mutated(lambda d: d["services"]["worker"].pop("pull_policy")))


def test_digest_checker_rejects_a_tag_only_image():
    assert check_external_images(mutated(lambda d: d["services"]["redis"].update(image="redis:7.4.12-alpine")))


def test_secret_checker_rejects_a_literal_key_and_a_literal_default():
    assert check_environment_secrets(mutated(lambda d: d["services"]["api"]["environment"].update(LUNAROUTE_API_KEY="abc")))
    assert check_environment_secrets(mutated(lambda d: d["services"]["api"]["environment"].update(
        FUSEKI_ADMIN_PASSWORD="${FUSEKI_ADMIN_PASSWORD:-admin}")))


def test_port_checker_rejects_a_wide_bind_and_a_published_worker():
    assert check_ports(mutated(lambda d: d["services"]["api"].update(ports=["8000:8000"])))
    assert check_ports(mutated(lambda d: d["services"]["worker"].update(ports=["${AFI_BIND_ADDRESS:-127.0.0.1}:${X_HOST_PORT:-1}:1"])))


def test_mount_checker_rejects_a_writable_or_extra_host_mount():
    assert check_host_mounts(mutated(lambda d: d["services"]["load"].update(volumes=["${AFI_DATA_DIR:-./data/rassed}:/srv/afi-data"])))
    assert check_host_mounts(mutated(lambda d: d["services"]["api"].update(volumes=["./data/rassed:/srv/data"])))


def test_dependency_checker_rejects_a_started_condition_and_a_list():
    def started(d):
        d["services"]["api"]["depends_on"]["postgres"]["condition"] = "service_started"
    assert check_dependencies(mutated(started))
    assert check_dependencies(mutated(lambda d: d["services"]["web"].update(depends_on=["api"])))


def test_worker_timeout_checker_rejects_a_short_timeout():
    assert check_worker_timeout(mutated(lambda d: d["services"]["worker"]["healthcheck"].update(timeout="10s")))


def test_load_checker_rejects_a_missing_entrypoint_or_profile():
    assert check_load(mutated(lambda d: d["services"]["load"].pop("entrypoint")))
    assert check_load(mutated(lambda d: d["services"]["load"].update(profiles=[])))


def test_build_args_and_env_file_checkers_reject_violations():
    assert check_no_build_args(mutated(lambda d: d["services"]["web"]["build"].update(args={"X": "1"})))
    assert check_env_files(mutated(lambda d: d["services"]["web"].update(env_file=[".env"])))
    assert check_env_files(mutated(lambda d: d["services"]["api"].update(env_file=[".env"])))


def test_fuseki_and_postgres_and_ci_checkers_reject_violations():
    assert check_fuseki(mutated(lambda d: d["services"]["fuseki"]["environment"].update(FUSEKI_ADMIN_PASSWORD="admin")))
    assert check_postgres_health(mutated(lambda d: d["services"]["postgres"]["healthcheck"].update(test=["CMD-SHELL", "pg_isready"])))
    assert check_ci_defaults(mutated(lambda d: d["services"]["api"].update(ports=["${AFI_BIND_ADDRESS:-127.0.0.1}:${API_HOST_PORT:-9000}:8000"])))


def test_opt_in_services_have_only_their_profile_and_no_dependants(compose):
    assert check_opt_in(compose) == []
    assert services(compose)["jaeger"]["profiles"] == ["observability"]


def test_opt_in_checker_rejects_a_missing_profile_and_a_dependant():
    assert check_opt_in(mutated(lambda d: d["services"]["jaeger"].pop("profiles")))
    assert check_opt_in(mutated(lambda d: d["services"]["jaeger"].update(profiles=["observability", "tools"])))
    assert check_opt_in(mutated(lambda d: d["services"]["api"]["depends_on"].update(jaeger={"condition": "service_started"})))
    assert check_opt_in(mutated(lambda d: d["services"]["jaeger"].update(image="docker.io/jaegertracing/jaeger:2.1.0")))
    assert check_opt_in(mutated(lambda d: d["services"]["api"]["depends_on"].update(
        **{"langfuse-web": {"condition": "service_healthy"}})))
    assert check_opt_in(mutated(lambda d: d["services"]["jaeger"].update(
        depends_on={"langfuse-redis": {"condition": "service_healthy"}})))
    assert check_opt_in(mutated(lambda d: d["services"]["langfuse-redis"].pop("profiles")))
    assert check_load(mutated(lambda d: d["services"]["api"].update(profiles=["observability"])))
    assert check_load(mutated(lambda d: d["services"]["load"].update(profiles=["observability"])))


def test_networks_isolate_fuseki(compose):
    assert check_networks(compose) == []
    assert {n for n, s in services(compose).items() if s.get("image") == PLATFORM_IMAGE} == {
        "migrate", "api", "worker", "voice", "load"}
    assert services(compose)["fuseki"]["environment"]["ENABLE_DATA_WRITE"] == "true"


def test_networks_checker_rejects_violations():
    assert check_networks(mutated(lambda d: d["services"]["fuseki"].update(networks=["default", "semantic"])))
    assert check_networks(mutated(lambda d: d["services"]["fuseki"].pop("networks")))
    assert check_networks(mutated(lambda d: d["networks"]["semantic"].pop("internal")))
    assert check_networks(mutated(lambda d: d["services"]["web"].update(networks=["default", "semantic"])))
    assert check_networks(mutated(lambda d: d["services"]["postgres"].update(networks=["semantic"])))
    assert check_networks(mutated(lambda d: d["services"]["redis"].update(networks=["semantic"])))
    assert check_networks(mutated(lambda d: d["services"]["worker"].update(networks=["default"])))
    assert check_networks(mutated(lambda d: d["services"]["load"].update(networks=["semantic"])))
    assert check_networks(mutated(lambda d: d["services"]["fuseki"]["environment"].update(ENABLE_UPDATE="true")))


# --- health check commands ----------------------------------------------------------------------------------

def check_health_commands(compose: dict) -> list[str]:
    problems = []

    def test_of(name: str) -> list:
        return services(compose)[name]["healthcheck"].get("test") or []

    for name in ("api", "worker", "voice"):
        if test_of(name) != ["CMD", "python", "-m", "app.healthcheck", name]:
            problems.append(f"{name}: health check is not the application command")
    web = test_of("web")
    if not (web[:2] == ["CMD", "node"] and any("http://127.0.0.1:3000/api/health" in part for part in web)
            and any("status===200" in part for part in web)):
        problems.append("web: health check does not fetch /api/health and require a 200")
    if test_of("redis") != ["CMD", "redis-cli", "ping"]:
        problems.append("redis: health check is not redis-cli ping")
    postgres = test_of("postgres")
    if not (postgres[:1] == ["CMD-SHELL"] and "pg_isready" in " ".join(postgres)):
        problems.append("postgres: health check is not pg_isready")
    fuseki = test_of("fuseki")
    if not (fuseki[:1] == ["CMD-SHELL"] and "wget" in " ".join(fuseki)
            and "http://127.0.0.1:3030/$$/ping" in " ".join(fuseki) and "|| exit 1" in " ".join(fuseki)):
        problems.append("fuseki: health check is not wget on /$/ping")
    return problems


def test_health_checks_call_the_commands_the_plan_states(compose):
    assert check_health_commands(compose) == []
    for name in ("api", "worker", "voice"):
        assert services(compose)[name]["healthcheck"]["test"] == ["CMD", "python", "-m", "app.healthcheck", name]


def test_health_command_checker_rejects_trivial_and_wrong_checks():
    for name in ("api", "worker", "voice"):
        assert check_health_commands(mutated(lambda d, n=name: d["services"][n]["healthcheck"].update(test=["CMD", "true"])))
    assert check_health_commands(mutated(lambda d: d["services"]["api"]["healthcheck"].update(
        test=["CMD", "python", "-m", "app.healthcheck", "voice"])))
    assert check_health_commands(mutated(lambda d: d["services"]["web"]["healthcheck"].update(test=["CMD", "true"])))
    assert check_health_commands(mutated(lambda d: d["services"]["redis"]["healthcheck"].update(test=["CMD", "true"])))
    assert check_health_commands(mutated(lambda d: d["services"]["postgres"]["healthcheck"].update(test=["CMD", "true"])))
    assert check_health_commands(mutated(lambda d: d["services"]["fuseki"]["healthcheck"].update(test=["CMD", "true"])))
