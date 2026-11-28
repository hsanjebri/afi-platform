"""Docker-free checks of the Dockerfiles, .env.example, the shell scripts and the initdb marker.
Each checker returns a list of violations and is tested on a bad fixture and on the real file."""

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PLATFORM_DOCKERFILE = REPO / "platform" / "Dockerfile"
WEB_DOCKERFILE = REPO / "web" / "Dockerfile"
POSTGRES_DOCKERFILE = REPO / "docker" / "postgres" / "Dockerfile"
DOCKERFILES = [PLATFORM_DOCKERFILE, WEB_DOCKERFILE, POSTGRES_DOCKERFILE]
INITDB = REPO / "docker" / "postgres" / "initdb" / "20-afi-stack-marker.sh"
SCRIPTS = REPO / "scripts" / "docker"
ENV_EXAMPLE = REPO / ".env.example"
COMPOSE_FILE = REPO / "docker-compose.yml"

DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|API_KEY|PRIVATE|CREDENTIAL", re.IGNORECASE)
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
PLATFORM_SOURCES = {
    "platform/pyproject.toml", "platform/conftest.py", "platform/app", "platform/kernel", "platform/modules",
    "platform/scripts", "data/rassed/rules", "eval",
}
WEB_SOURCES = {
    "package.json", "package-lock.json", ".npmrc", "next.config.ts", "tsconfig.json", "proxy.ts",
    "app", "components", "i18n", "lib", "messages", "public",
}
NOT_EXECUTABLE = {"lib.sh"}


def instructions(text: str) -> list[tuple[str, str]]:
    """(INSTRUCTION, arguments) pairs; continuation lines joined, comments and blank lines dropped."""
    joined, pending = [], ""
    for raw in text.splitlines():
        line = raw.rstrip()
        if not pending and (not line.strip() or line.lstrip().startswith("#")):
            continue
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        joined.append(pending + line)
        pending = ""
    result = []
    for line in joined:
        keyword, _, rest = line.strip().partition(" ")
        result.append((keyword.upper(), rest.strip()))
    return result


def stages(text: str) -> list[list[tuple[str, str]]]:
    out: list[list[tuple[str, str]]] = []
    for keyword, rest in instructions(text):
        if keyword == "FROM":
            out.append([])
        out[-1].append((keyword, rest))
    return out


def stage_names(text: str) -> list[str]:
    names = []
    for keyword, rest in instructions(text):
        if keyword == "FROM":
            match = re.search(r"\bAS\s+(\S+)", rest, re.IGNORECASE)
            if match:
                names.append(match.group(1))
    return names


# --- checkers ---------------------------------------------------------------------------------------------

def check_from_pinned(text: str) -> list[str]:
    problems, seen = [], set()
    for keyword, rest in instructions(text):
        if keyword != "FROM":
            continue
        image = [t for t in rest.split() if not t.startswith("--")][0]
        if image not in seen and not DIGEST.search(image):
            problems.append(f"FROM {image} is not pinned by digest")
        match = re.search(r"\bAS\s+(\S+)", rest, re.IGNORECASE)
        if match:
            seen.add(match.group(1))
    return problems


def check_final_user(text: str) -> list[str]:
    users = [rest for keyword, rest in stages(text)[-1] if keyword == "USER"]
    if not users:
        return ["no USER in the final stage"]
    if users[-1].split(":")[0] in ("root", "0"):
        return ["the final USER is root"]
    return []


def check_secret_names(text: str) -> list[str]:
    problems = []
    for keyword, rest in instructions(text):
        if keyword in ("ARG", "ENV"):
            names = [part.split("=", 1)[0] for part in rest.split()] if "=" in rest else [rest.split()[0]]
            problems += [f"{keyword} {n} looks like a secret" for n in names if SECRET_NAME.search(n)]
    return problems


def check_copy_sources(text: str, allowed: set[str]) -> list[str]:
    problems = []
    own = []
    for keyword, rest in instructions(text):
        if keyword == "FROM":
            match = re.search(r"\bAS\s+(\S+)", rest, re.IGNORECASE)
            current = match.group(1) if match else None
        elif keyword == "ADD":
            problems.append("ADD is not allowed")
        elif keyword == "COPY":
            tokens = rest.split()
            source_stage = None
            while tokens and tokens[0].startswith("--"):
                flag = tokens.pop(0)
                if flag.startswith("--from="):
                    source_stage = flag.split("=", 1)[1]
            if source_stage is not None:
                if source_stage not in own:
                    problems.append(f"COPY --from={source_stage} is not an earlier stage of the same file")
                continue
            for source in tokens[:-1]:
                clean = source.rstrip("/")
                if source in (".", "./", "*") or clean in (".", "") or "*" in source:
                    problems.append(f"COPY of {source} is not a named path")
                elif allowed and clean.removeprefix("./") not in allowed:
                    problems.append(f"COPY of {source} is not in the allowed list")
        if keyword == "FROM" and current:
            own.append(current)
    return problems


def check_healthcheck(text: str) -> list[str]:
    return [] if any(k == "HEALTHCHECK" and "NONE" not in r.upper() for k, r in instructions(text)) else ["no HEALTHCHECK"]


def check_env_example(text: str) -> list[str]:
    problems = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if SECRET_NAME.search(key) and value.strip() not in ("", "change_me"):
            problems.append(f"{key} holds a value that is not empty or change_me")
    return problems


def initdb_marker(text: str) -> tuple[str, str] | None:
    """(setting, value) of the `SET <setting> = %L ... '<value>'` statement of the init script."""
    match = re.search(r"SET\s+([A-Za-z_][\w.]*)\s*=\s*%L'\s*,\s*current_database\(\)\s*,\s*'([^']*)'", text)
    if match is None:
        match = re.search(r"SET\s+([A-Za-z_][\w.]*)\s*=\s*'([^']*)'", text)
    return (match.group(1), match.group(2)) if match else None


def initdb_problems(text: str, setting: str, marker: str) -> list[str]:
    found = initdb_marker(text)
    return [] if found == (setting, marker) else [f"init script writes {found}, the loader accepts {(setting, marker)}"]


def git_modes(paths: list[str]) -> dict[str, str]:
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-s", "--", *paths],
                         capture_output=True, text=True, check=True).stdout
    modes = {}
    for line in out.splitlines():
        meta, _, path = line.partition("\t")
        modes[path] = meta.split()[0]
    return modes


def mode_problems(modes: dict[str, str], listed: list[str]) -> list[str]:
    problems = []
    for path in listed:
        expected = "100644" if Path(path).name in NOT_EXECUTABLE else "100755"
        if modes.get(path) != expected:
            problems.append(f"{path}: mode {modes.get(path)}, expected {expected}")
    return problems


def shell_files() -> list[Path]:
    return sorted(SCRIPTS.glob("*.sh")) + [INITDB]


def shell_problems(path: Path, data: bytes | None = None) -> list[str]:
    data = path.read_bytes() if data is None else data
    if b"\r" in data:
        return [f"{path.name}: CR found (not LF only)"]
    shell = "sh" if path == INITDB else "bash"
    run = subprocess.run([shell, "-n"], input=data, capture_output=True)
    return [] if run.returncode == 0 else [f"{path.name}: {shell} -n failed"]


# --- tests: Dockerfiles -------------------------------------------------------------------------------------

@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=lambda p: p.parent.name)
def test_every_from_is_pinned(dockerfile):
    assert check_from_pinned(dockerfile.read_text()) == []


def test_from_checker_rejects_a_tag_only_base():
    text = PLATFORM_DOCKERFILE.read_text()
    assert check_from_pinned(re.sub(r"@sha256:[0-9a-f]{64}", "", text))


@pytest.mark.parametrize("dockerfile", [PLATFORM_DOCKERFILE, WEB_DOCKERFILE], ids=lambda p: p.parent.name)
def test_final_user_is_not_root(dockerfile):
    assert check_final_user(dockerfile.read_text()) == []


def test_final_user_checker_rejects_root_and_a_missing_user():
    text = PLATFORM_DOCKERFILE.read_text()
    assert check_final_user(text.replace("USER 10001", "USER root"))
    assert check_final_user(text.replace("USER 10001", ""))
    assert check_final_user(WEB_DOCKERFILE.read_text().replace("USER node", "USER 0"))


@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=lambda p: p.parent.name)
def test_no_secret_like_arg_or_env(dockerfile):
    assert check_secret_names(dockerfile.read_text()) == []


def test_secret_name_checker_rejects_secret_names():
    assert check_secret_names("ARG API_TOKEN\nFROM x\n")
    assert check_secret_names(PLATFORM_DOCKERFILE.read_text() + "\nENV LUNAROUTE_API_KEY=abc\n")


@pytest.mark.parametrize("dockerfile", DOCKERFILES, ids=lambda p: p.parent.name)
def test_copy_sources_are_named_paths_or_own_stages(dockerfile):
    assert check_copy_sources(dockerfile.read_text(), set()) == []


def test_copy_checker_rejects_add_copy_all_and_foreign_stage():
    text = WEB_DOCKERFILE.read_text()
    assert check_copy_sources(text + "\nADD x /y\n", set())
    assert check_copy_sources(text + "\nCOPY . .\n", set())
    assert check_copy_sources(text + "\nCOPY --from=node:22 /a /b\n", set())
    assert check_copy_sources(text.replace("--from=deps", "--from=later"), set())


def test_platform_copies_only_allowed_sources():
    text = PLATFORM_DOCKERFILE.read_text()
    assert check_copy_sources(text, PLATFORM_SOURCES) == []
    assert check_copy_sources(text + "\nCOPY data/dalila /srv/x\n", PLATFORM_SOURCES)
    assert check_copy_sources(text + "\nCOPY data/rassed/raw /srv/x\n", PLATFORM_SOURCES)


def test_web_copies_only_allowed_sources():
    text = WEB_DOCKERFILE.read_text()
    assert check_copy_sources(text, WEB_SOURCES) == []
    assert check_copy_sources(text + "\nCOPY .env.local ./\n", WEB_SOURCES)


@pytest.mark.parametrize("dockerfile", [PLATFORM_DOCKERFILE, WEB_DOCKERFILE], ids=lambda p: p.parent.name)
def test_platform_and_web_declare_healthcheck(dockerfile):
    assert check_healthcheck(dockerfile.read_text()) == []
    assert check_healthcheck(re.sub(r"(?m)^HEALTHCHECK.*$", "", dockerfile.read_text()))


def test_next_config_is_standalone():
    assert re.search(r"output:\s*[\"']standalone[\"']", (REPO / "web" / "next.config.ts").read_text())


def test_web_npmrc_holds_no_token():
    text = (REPO / "web" / ".npmrc").read_text()
    assert not re.search(r"_authToken|_auth\b|_password|:_|//[^\s]+:", text)


# --- tests: .env.example ------------------------------------------------------------------------------------

def test_env_example_has_no_secret_values():
    assert check_env_example(ENV_EXAMPLE.read_text()) == []
    assert check_env_example("LUNAROUTE_API_KEY=x\n")
    assert check_env_example(ENV_EXAMPLE.read_text().replace("POSTGRES_PASSWORD=change_me", "POSTGRES_PASSWORD=hunter2"))


def test_env_example_documents_stack_variables_with_compose_defaults():
    compose_text = COMPOSE_FILE.read_text()
    env = dict(line.split("=", 1) for line in ENV_EXAMPLE.read_text().splitlines()
               if line.strip() and not line.startswith("#") and "=" in line)
    variables = ["AFI_IMAGE_TAG", "AFI_BIND_ADDRESS", "POSTGRES_HOST_PORT", "REDIS_HOST_PORT", "API_HOST_PORT",
                 "WEB_HOST_PORT", "API_SESSION_COOKIE", "AFI_DATA_DIR", "FUSEKI_ADMIN_PASSWORD"]
    for name in variables:
        defaults = set(re.findall(r"(?<!\$)\$\{" + name + r":-([^}]*)\}", compose_text))
        assert len(defaults) == 1, f"{name}: no single default in the Compose file"
        assert name in env, f"{name} is not documented in .env.example"
        assert env[name] == defaults.pop(), f"{name}: .env.example differs from the Compose default"


# --- tests: initdb marker -----------------------------------------------------------------------------------

def test_initdb_marker_matches_loader():
    from app.load_data import _MARKER_QUERY, STACK_MARKER, STACK_SETTING, marker_in

    text = INITDB.read_text()
    assert initdb_problems(text, STACK_SETTING, STACK_MARKER) == []
    assert marker_in([f"{STACK_SETTING}={STACK_MARKER}"])
    query = str(_MARKER_QUERY)
    assert "pg_db_role_setting" in query and "current_database()" in query
    assert "current_setting" not in query
    # a different value or setting in the init script no longer matches the loader
    assert initdb_problems(text.replace("'compose'", "'compose2'"), STACK_SETTING, STACK_MARKER)
    assert initdb_problems(text.replace("afi.stack", "afi.other"), STACK_SETTING, STACK_MARKER)


# --- tests: shell files -------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", shell_files(), ids=lambda p: p.name)
def test_shell_files_are_lf_and_parse(path):
    assert shell_problems(path) == []


def test_shell_checker_rejects_crlf_and_a_syntax_error():
    lib = SCRIPTS / "lib.sh"
    assert shell_problems(lib, lib.read_bytes().replace(b"\n", b"\r\n"))
    assert shell_problems(lib, b"if then fi (\n")


def test_initdb_script_is_posix_sh():
    # it runs under the image's sh: no bash-only syntax required, and no bash strict mode needed
    assert INITDB.read_text().startswith("#!/bin/sh")
    assert subprocess.run(["sh", "-n", str(INITDB)]).returncode == 0


def test_script_modes_in_git():
    listed = [str(p.relative_to(REPO)) for p in shell_files()]
    modes = git_modes(listed)
    assert mode_problems(modes, listed) == []
    # the checker itself: an executable lib.sh or a plain script is a violation
    assert mode_problems({"scripts/docker/lib.sh": "100755"}, ["scripts/docker/lib.sh"])
    assert mode_problems({"scripts/docker/smoke.sh": "100644"}, ["scripts/docker/smoke.sh"])
    assert mode_problems({}, ["scripts/docker/smoke.sh"])


# --- tests: scripts that run without Docker ------------------------------------------------------------------

def clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k not in ("AFI_IMAGE_TAG", "COMPOSE_PROJECT_NAME", "DOCKER", "WSLENV")}
    env.update(extra)
    return env


def run_script(name: str, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SCRIPTS / name), *args], capture_output=True, text=True,
                          env=clean_env() if env is None else env, timeout=60)


def checkout_env(folder: Path) -> dict[str, str]:
    run = run_script("checkout-env.sh", str(folder))
    assert run.returncode == 0, run.stderr
    return dict(line.split("=", 1) for line in run.stdout.splitlines())


def test_checkout_env_is_stable_distinct_and_valid(tmp_path):
    names = {".hidden": "hidden", "---": "checkout", "répertoire-ünï": "r-pertoire-n", "x" * 100: "x" * 40,
             "My Repo_2": "my-repo-2"}
    for name, slug in names.items():
        folder = tmp_path / "p" / name
        folder.mkdir(parents=True)
        first = checkout_env(folder)
        assert checkout_env(folder) == first
        tag, project = first["AFI_IMAGE_TAG"], first["COMPOSE_PROJECT_NAME"]
        assert TAG_RE.match(tag) and TAG_RE.match(project)
        assert re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", tag)
        assert tag.startswith(slug + "-") and re.fullmatch(r"[0-9a-f]{8}", tag.rsplit("-", 1)[1])
        assert len(tag.rsplit("-", 1)[0]) <= 40
        assert project == "afi-" + tag
    one, two = tmp_path / "a" / "same", tmp_path / "b" / "same"
    one.mkdir(parents=True)
    two.mkdir(parents=True)
    assert checkout_env(one)["AFI_IMAGE_TAG"] != checkout_env(two)["AFI_IMAGE_TAG"]
    assert checkout_env(one)["COMPOSE_PROJECT_NAME"] != checkout_env(two)["COMPOSE_PROJECT_NAME"]
    assert run_script("checkout-env.sh", str(tmp_path / "absent")).returncode == 1


def test_build_and_smoke_resolve_the_same_tag():
    for value in (None, "mine-1a2b3c4d", "v1.2_x"):
        env = clean_env(**({} if value is None else {"AFI_IMAGE_TAG": value}))
        build = run_script("build-images.sh", "--print-tag", env=env)
        smoke = run_script("smoke.sh", "--print-tag", env=env)
        assert build.returncode == smoke.returncode == 0
        assert build.stdout == smoke.stdout == f"{value or 'dev'}\n"
    # an explicit --tag is what the build prints; the smoke reads the same value from the variable
    assert run_script("build-images.sh", "--tag", "viaflag", "--print-tag").stdout == "viaflag\n"
    assert run_script("smoke.sh", "--print-tag", env=clean_env(AFI_IMAGE_TAG="viaflag")).stdout == "viaflag\n"
    for bad in ("bad tag!", "-leading", "x" * 129):
        env = clean_env(AFI_IMAGE_TAG=bad)
        assert run_script("build-images.sh", "--print-tag", env=env).returncode == 1
        assert run_script("smoke.sh", "--print-tag", env=env).returncode == 1


# --- tests: initdb statement is database-level and executed -------------------------------------------------

def initdb_statement_problems(text: str) -> list[str]:
    """The marker must be an ALTER DATABASE for the current database, built by a SELECT and run by \\gexec."""
    problems = []
    if re.search(r"ALTER\s+ROLE", text, re.IGNORECASE):
        problems.append("the init script alters a role")
    statements = [line for line in text.splitlines()
                  if re.search(r"ALTER\s+DATABASE\s+%I\s+SET\s+afi\.stack\b", line)]
    if len(statements) != 1:
        return problems + [f"expected one ALTER DATABASE ... SET afi.stack statement, found {len(statements)}"]
    line = statements[0].strip()
    if not line.upper().startswith("SELECT FORMAT("):
        problems.append("the statement is not built by SELECT format(...)")
    if "current_database()" not in line:
        problems.append("the statement does not target the current database")
    if not line.endswith("\\gexec"):
        problems.append("the statement is not executed by \\gexec")
    return problems


def test_initdb_alters_the_database_and_executes_the_statement():
    text = INITDB.read_text()
    assert initdb_statement_problems(text) == []
    assert "ON_ERROR_STOP=1" in text  # a failing statement must fail the init
    # bad fixtures: a role setting, a statement that is built and never run, a statement run without being built
    assert initdb_statement_problems(text.replace("ALTER DATABASE", "ALTER ROLE"))
    assert initdb_statement_problems(text.replace(" \\gexec", ""))
    assert initdb_statement_problems(text.replace("current_database()", "'afi'"))
    assert initdb_statement_problems(text.replace("SELECT format(", "SELECT concat("))
    assert initdb_statement_problems(text + "\nALTER ROLE afi SET afi.stack = 'compose';\n")
    assert initdb_statement_problems(text.replace("SET afi.stack", "SET afi.other"))
