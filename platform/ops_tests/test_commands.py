"""Docker-free checks that the documented commands match the Compose file, the loader's parser and the scripts."""

import re
import shlex
import subprocess
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
README = REPO / "README.md"
DOCKER_DOC = REPO / "docs" / "docker.md"
SCRIPTS = REPO / "scripts" / "docker"
COMPOSE_FILE = REPO / "docker-compose.yml"
SUBCOMMANDS = {"up", "down", "run", "exec", "build", "ps", "logs", "port", "config", "stop", "start"}
# options of `docker compose` itself, and of its subcommands, that take a value
VALUE_OPTIONS = {"-p", "--project-name", "--env-file", "-f", "--file", "-e", "--env", "--profile", "--wait-timeout"}
SHELL_STOPS = {"|", "||", "&&", ";", ">", ">/dev/null", "2>&1"}


def readme_docker_section() -> str:
    text = README.read_text(encoding="utf-8")
    start = text.index("## Pile Docker complète")
    end = text.find("\n## ", start + 1)
    return text[start:end if end != -1 else len(text)]


def code_spans(text: str) -> list[str]:
    """Lines of fenced blocks and inline `code` spans."""
    spans, in_fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            spans.append(line)
        else:
            spans.extend(re.findall(r"`([^`]+)`", line))
    return spans


def compose_services() -> set[str]:
    return set(yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))["services"])


def script_options(name: str) -> set[str]:
    """Options handled by a script's `case` loop: lines such as `-h | --help)` and `--tag)`."""
    options: set[str] = set()
    for line in (SCRIPTS / name).read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s+(-[-\w]+(?:\s*\|\s*-[-\w]+)*)\)", line)
        if match:
            options.update(part.strip() for part in match.group(1).split("|"))
    return options


def loader_parser():
    from app.load_data import build_parser
    return build_parser()


def parse_loader_args(args: list[str]) -> list[str]:
    """Problems with the arguments appended after `load`: only `--` options, accepted by the parser."""
    problems = [f"loader argument {a} is not a -- option or its value" for a in args[:1] if not a.startswith("--")]
    if problems:
        return problems
    parser = loader_parser()
    try:
        parser.parse_args(args)
    except SystemExit:
        return [f"the loader's parser refuses {args}"]
    return []


def compose_command_problems(span: str, services: set[str]) -> list[str]:
    """Problems with each `docker compose ...` command found in a span."""
    problems = []
    for found in re.finditer(r"docker compose\b([^`\n]*)", span):
        tokens = shlex.split(found.group(1), posix=True)
        for index, token in enumerate(tokens):
            if token in SHELL_STOPS:
                tokens = tokens[:index]
                break
        # global options, then the subcommand
        position = 0
        while position < len(tokens) and tokens[position].startswith("-"):
            position += 2 if tokens[position] in VALUE_OPTIONS else 1
        if position >= len(tokens):
            continue
        sub = tokens[position]
        if sub not in SUBCOMMANDS:
            problems.append(f"unknown docker compose subcommand {sub}")
            continue
        rest, position = tokens[position + 1:], 0
        service_index = None
        while position < len(rest):
            if rest[position].startswith("-"):
                position += 2 if rest[position] in VALUE_OPTIONS else 1
                continue
            if service_index is None:
                service_index = position
                if sub in ("run", "exec"):
                    break
            if rest[position] not in services:
                problems.append(f"{sub}: {rest[position]} is not a Compose service")
            position += 1
        if sub in ("run", "exec"):
            if service_index is None:
                problems.append(f"{sub}: no service")
                continue
            service = rest[service_index]
            if service not in services:
                problems.append(f"{sub}: {service} is not a Compose service")
            if sub == "run" and service == "load":
                problems += parse_loader_args(rest[service_index + 1:])
    return problems


def script_command_problems(span: str) -> list[str]:
    problems = []
    for found in re.finditer(r"scripts/docker/([\w.-]+\.sh)([^`\n]*)", span):
        name, rest = found.group(1), found.group(2)
        if not (SCRIPTS / name).is_file():
            problems.append(f"{name}: no such script")
            continue
        known = script_options(name)
        for option in re.findall(r"(?<![\w-])(--?[A-Za-z][-\w]*)", rest):
            if option not in known:
                problems.append(f"{name}: the script does not accept {option}")
    return problems


def documented_commands_problems(spans: list[str]) -> list[str]:
    services = compose_services()
    problems = []
    for span in spans:
        problems += compose_command_problems(span, services)
        problems += script_command_problems(span)
    return problems


def workflow_changes(repo: Path, base: str) -> list[str]:
    """Files under .github/workflows that differ between `base` and the working tree (committed or not)."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout
    changed = set(git("diff", "--name-only", base, "--", ".github/workflows").split())
    changed |= set(git("ls-files", "--others", "--exclude-standard", "--", ".github/workflows").split())
    return sorted(changed)


def merge_base(repo: Path, ref: str = "origin/main") -> str | None:
    """The merge base with `ref`, or None when it cannot be computed (a shallow checkout has no such history)."""
    run = subprocess.run(["git", "-C", str(repo), "merge-base", "HEAD", ref], capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 and run.stdout.strip() else None


# --- tests -----------------------------------------------------------------------------------------------

def test_documented_commands_match_compose_and_parser():
    spans = code_spans(readme_docker_section()) + code_spans(DOCKER_DOC.read_text(encoding="utf-8"))
    assert any("run --rm load" in s for s in spans)
    assert documented_commands_problems(spans) == []
    # the entrypoint is what makes arguments after `load` reach the parser
    load = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))["services"]["load"]
    assert load["entrypoint"] == ["python", "-m", "app.load_data"]
    assert loader_parser().prog == "python -m app.load_data"


def test_documented_command_checker_rejects_bad_commands():
    bad = [
        "docker compose run --rm loader",                       # unknown service
        "docker compose run --rm load --nope",                  # option the parser refuses
        "docker compose run --rm load json",                    # not a -- option
        "docker compose up -d --wait nothing",                  # unknown service
        "docker compose frobnicate",                            # unknown subcommand
        "scripts/docker/smoke.sh --fast",                       # option the script does not take
        "scripts/docker/missing.sh",                            # script that does not exist
    ]
    for command in bad:
        assert documented_commands_problems([command]), command
    good = ["docker compose run --rm load --json", "docker compose run --rm load --data-dir /x --json",
            "docker compose up -d --wait", "docker compose down -v", "scripts/docker/smoke.sh --no-build --keep",
            "scripts/docker/build-images.sh --tag t --print-tag",
            'docker compose exec postgres psql -U afi -d afi -c "ALTER DATABASE afi SET afi.stack = \'compose\'"']
    for command in good:
        assert documented_commands_problems([command]) == [], command


def test_documented_scripts_exist_and_accept_their_options():
    for name in ("build-images.sh", "smoke.sh"):
        run = subprocess.run(["bash", str(SCRIPTS / name), "--print-tag"], capture_output=True, text=True,
                             env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())}, timeout=60)
        assert run.returncode == 0 and run.stdout == "dev\n", name
        assert "--print-tag" in script_options(name)
    assert {"--no-build", "--keep", "--print-env"} <= script_options("smoke.sh")


def test_smoke_createdb_names_the_role():
    text = (SCRIPTS / "smoke.sh").read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if "createdb" in line and not line.lstrip().startswith("#")]
    assert lines and all('-U "$POSTGRES_USER"' in line for line in lines)
    # bad fixture: the role is not named
    assert not all('-U "$POSTGRES_USER"' in line for line in
                   text.replace('createdb -U "$POSTGRES_USER"', "createdb").splitlines() if "createdb" in line)


def test_docker_doc_holds_the_workflow_block_calling_the_build_script():
    text = DOCKER_DOC.read_text(encoding="utf-8")
    block = re.search(r"```yaml\n(.*?)```", text, re.DOTALL)
    assert block, "no yaml block in docs/docker.md"
    jobs = yaml.safe_load(block.group(1))
    runs = [step.get("run", "") for step in jobs["images"]["steps"]]
    assert "scripts/docker/build-images.sh" in runs
    assert any(run.startswith("scripts/docker/smoke.sh") for run in runs)
    assert "tests.yml" in text


def test_no_workflow_file_changed_by_this_branch(tmp_path):
    # The gate itself, proved on a temporary repository, so it never depends on the checkout's history.
    repo = tmp_path / "r"
    repo.mkdir()
    def git(*args: str):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       check=True, capture_output=True)
    git("init", "-q")
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "tests.yml").write_text("a: 1\n")
    (repo / "other.txt").write_text("x\n")
    git("add", ".")
    git("commit", "-q", "-m", "base")
    base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert workflow_changes(repo, base) == []
    (repo / "other.txt").write_text("y\n")
    git("commit", "-qam", "other")
    assert workflow_changes(repo, base) == []
    (repo / ".github" / "workflows" / "images.yml").write_text("b: 1\n")
    assert workflow_changes(repo, base) == [".github/workflows/images.yml"]
    git("add", ".")
    git("commit", "-q", "-m", "new workflow")
    (repo / ".github" / "workflows" / "tests.yml").write_text("a: 2\n")
    assert workflow_changes(repo, base) == [".github/workflows/images.yml", ".github/workflows/tests.yml"]
    # a repository without the reference (the shallow checkout case) yields no merge base, never an error
    assert merge_base(repo, "origin/main") is None

    # the real checkout: checked whenever the history allows it; in a shallow checkout there is nothing to diff
    base = merge_base(REPO)
    if base is not None:
        assert workflow_changes(REPO, base) == []
