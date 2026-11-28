"""Docker-free checks of scripts/docker/smoke.sh and smoke_pages.py. The script is run only with --print-env and
--print-tag, which exit before any Docker call; otherwise its text is read."""

import ast
import importlib.util
import os
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SMOKE = REPO / "scripts" / "docker" / "smoke.sh"
SMOKE_PAGES = REPO / "scripts" / "docker" / "smoke_pages.py"
WEB_COOKIE_TS = REPO / "web" / "lib" / "auth" / "cookie.ts"
COMPOSE_WORD = re.compile(r"(?<![\w.%-])compose\b")


def code_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def function_body(text: str, name: str) -> list[str]:
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{name}()"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
    return lines[start:end + 1]


def is_hint(line: str) -> bool:
    return line.lstrip().startswith(("echo ", "printf ")) and "$SMOKE_PROJECT" in line


def compose_problems(text: str) -> list[str]:
    problems = []
    for line in code_lines(text):
        if COMPOSE_WORD.search(line):
            is_sc = line.lstrip().startswith("sc()") and '-p "$SMOKE_PROJECT"' in line
            if not (is_sc or is_hint(line)):
                problems.append(f"compose call outside sc: {line.strip()}")
        if re.search(r"\bdown\b", line) and not is_hint(line):
            if not line.lstrip().startswith("sc down"):
                problems.append(f"down not through sc: {line.strip()}")
    downs = [line for line in function_body(text, "teardown") if line.lstrip().startswith("sc down")]
    total = [line for line in code_lines(text) if line.lstrip().startswith("sc down")]
    if len(downs) != len(total) or not downs:
        problems.append("sc down is not only inside teardown")
    assigned = [line for line in code_lines(text) if re.match(r"\s*(readonly\s+)?SMOKE_PROJECT=", line)]
    if len(assigned) != 1 or not assigned[0].startswith("readonly "):
        problems.append("SMOKE_PROJECT is not assigned exactly once, as readonly")
    return problems


def caller_name_problems(text: str) -> list[str]:
    lines = [line.strip() for line in code_lines(text) if "COMPOSE_PROJECT_NAME" in line]
    problems = [f"COMPOSE_PROJECT_NAME read: {line}" for line in lines if line != "unset COMPOSE_PROJECT_NAME"]
    return problems if "unset COMPOSE_PROJECT_NAME" in lines else problems + ["the caller's name is not unset"]


def teardown_problems(text: str) -> list[str]:
    body = function_body(text, "teardown")
    compare = next((i for i, line in enumerate(body) if '"$token" = "$SMOKE_TOKEN"' in line), None)
    down = next((i for i, line in enumerate(body) if line.lstrip().startswith("sc down")), None)
    if compare is None or down is None or compare > down:
        return ["the token comparison does not come before sc down"]
    refusal = body[next(i for i in range(compare, len(body)) if body[i].strip() == "else") + 1:]
    refusal = refusal[:next(i for i, line in enumerate(refusal) if line.strip() == "fi")]
    removals = [line for line in refusal if re.search(r"\b(down|rm|prune|remove)\b", line) and "echo" not in line]
    return [f"the refusal branch removes: {line.strip()}" for line in removals]


def data_problems(text: str) -> list[str]:
    return ["the script mentions data/rassed"] if "data/rassed" in text else []


def run_print_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("AFI_IMAGE_TAG", "DOCKER")}
    env.update(extra)
    run = subprocess.run(["bash", str(SMOKE), "--print-env"], capture_output=True, text=True, env=env, timeout=60)
    assert run.returncode == 0, run.stderr
    return dict(line.split("=", 1) for line in run.stdout.splitlines() if "=" in line)


def scratch_entries() -> set[str]:
    return {p.name for p in REPO.parent.glob(".smoke-*")}


def load_pages_module():
    spec = importlib.util.spec_from_file_location("smoke_pages_under_test", SMOKE_PAGES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- project ---------------------------------------------------------------------------------------------

def test_smoke_never_uses_caller_project_name():
    printed = run_print_env(COMPOSE_PROJECT_NAME="afi-dev-stack")
    assert printed["SMOKE_PROJECT"] != "afi-dev-stack"
    text = SMOKE.read_text()
    assert caller_name_problems(text) == []
    assert [line for line in code_lines(text) if "COMPOSE_PROJECT_NAME" in line] == ["unset COMPOSE_PROJECT_NAME"]
    # bad fixtures: reading the variable, or using it in a call, is reported
    assert caller_name_problems(text + '\nP="${COMPOSE_PROJECT_NAME:-x}"\n')
    assert caller_name_problems(text.replace("unset COMPOSE_PROJECT_NAME", ""))


def test_smoke_project_is_random_and_prefixed():
    before = scratch_entries()
    first = run_print_env(COMPOSE_PROJECT_NAME="afi-dev-stack", AFI_DATA_DIR="./data/rassed")
    second = run_print_env(COMPOSE_PROJECT_NAME="afi-dev-stack", AFI_DATA_DIR="./data/rassed")
    for printed in (first, second):
        assert re.fullmatch(r"afi-smoke-[0-9a-f]{8}", printed["SMOKE_PROJECT"])
    assert first["SMOKE_PROJECT"] != second["SMOKE_PROJECT"]
    assert scratch_entries() == before, "a scratch folder was left behind"


def test_every_compose_call_and_down_use_generated_project():
    text = SMOKE.read_text()
    assert compose_problems(text) == []
    # bad fixtures: a bare compose call, a down outside sc, an unprotected project name
    assert compose_problems(text + '\n"$D" compose up -d\n')
    assert compose_problems(text + '\n"$D" compose -p "$SMOKE_PROJECT" up -d\n')
    assert compose_problems(text.replace("      sc down -v", "      docker volume down -v"))
    assert compose_problems(text.replace("readonly SMOKE_PROJECT=", "SMOKE_PROJECT="))
    assert compose_problems(text.replace('compose -p "$SMOKE_PROJECT"', "compose"))
    assert compose_problems(text + '\nSMOKE_PROJECT=other\n')


def test_teardown_checks_marker_before_down():
    text = SMOKE.read_text()
    assert teardown_problems(text) == []
    # bad fixtures: down before the comparison, a refusal branch that removes, no comparison at all
    moved = text.replace('if [ -n "$token" ] && [ "$token" = "$SMOKE_TOKEN" ]; then',
                         'sc down -v --remove-orphans\n    if [ -n "$token" ] && [ "$token" = "$SMOKE_TOKEN" ]; then')
    assert teardown_problems(moved)
    assert teardown_problems(text.replace('echo "TEARDOWN REFUSED: marker missing or foreign"', "sc down -v"))
    assert teardown_problems(text.replace('[ "$token" = "$SMOKE_TOKEN" ]', "true"))


# --- data folder -------------------------------------------------------------------------------------------

def test_smoke_data_dir_is_empty_scratch_and_overrides_env():
    printed = run_print_env(AFI_DATA_DIR="./data/rassed")
    value = printed["AFI_DATA_DIR"]
    assert value != "./data/rassed"
    resolved = (REPO / value).resolve()
    assert resolved.name.startswith(".smoke-data-")
    assert not resolved.is_relative_to(REPO.resolve())
    assert not resolved.exists(), "the scratch data folder was not removed on exit"
    text = SMOKE.read_text()
    assert 'scratch_dir smoke-data' in text
    assert re.search(r'^AFI_DATA_DIR="\.\./\$\(basename "\$DATA_ABS"\)"$', text, re.MULTILINE)
    assert 'find "$DATA_ABS" -mindepth 1' in text, "the empty-folder assertion is missing"
    assert 'AFI_DATA_DIR=' in "\n".join(line for line in code_lines(text) if line.startswith("AFI_DATA_DIR="))
    assert "AFI_DATA_DIR:-" not in text, "the script must not read the caller's AFI_DATA_DIR"


def test_smoke_never_references_checkout_data():
    text = SMOKE.read_text()
    assert data_problems(text) == []
    assert data_problems(text + "\nAFI_DATA_DIR=./data/rassed\n")


# --- smoke_pages.py ------------------------------------------------------------------------------------------

def test_page_marker_ignores_serialized_messages():
    has_marker = load_pages_module().rendered_has_marker
    texts = ["Total", "21"]
    catalogue = '<script id="__NEXT_DATA__">{"messages":{"dashboard":{"x":"Total 21"}}}</script>'
    # the expected text only inside a script
    assert not has_marker(f"<html><body>{catalogue}<div data-testid=\"rassed-dashboard\"></div></body></html>",
                          "rassed-dashboard", texts)
    assert not has_marker(f"<body>{catalogue}<p>nothing</p></body>", "rassed-dashboard", texts)
    # the test id only inside a script string
    assert not has_marker('<body><script>self.__next_f.push(["<div data-testid=\\"dalila-page\\">Dalila</div>"])</script></body>',
                          "dalila-page", ["Dalila"])
    # the test id inside a template, with an empty real element
    assert not has_marker('<body><template><div data-testid="dalila-page">Dalila</div></template>'
                          '<div data-testid="dalila-page"></div></body>', "dalila-page", ["Dalila"])
    # the element present without the text
    assert not has_marker('<body><div data-testid="dalila-page">Autre</div></body>', "dalila-page", ["Dalila"])
    # an empty element, with an empty list of texts
    assert not has_marker('<body><div data-testid="dalila-page"></div></body>', "dalila-page", [])
    # a real element with the text, plus the whole catalogue in a script
    assert has_marker(f'<body>{catalogue}<main data-testid="rassed-dashboard"><p>Total</p> <span>21</span></main></body>',
                      "rassed-dashboard", texts)
    # an entity in the text
    assert has_marker('<body><div data-testid="dalila-page">Fiches &amp; r&eacute;sultats</div></body>',
                      "dalila-page", ["Fiches & résultats"])
    # nested markup inside the element counts, text after the element does not
    assert not has_marker('<body><div data-testid="dalila-page"><b></b></div><p>Dalila</p></body>', "dalila-page", ["Dalila"])


def test_smoke_web_cookie_matches_the_web_app():
    ts = re.search(r'SESSION_COOKIE\s*=\s*"([^"]+)"', WEB_COOKIE_TS.read_text())
    py = re.search(r'^WEB_SESSION_COOKIE\s*=\s*"([^"]+)"', SMOKE_PAGES.read_text(), re.MULTILINE)
    assert ts and py and ts.group(1) == py.group(1)
    # the web app's cookie is not the API's: sending the API cookie name to the web proxy would not sign in
    assert py.group(1) != "afi_session"


def secret_prints(source: str) -> list[str]:
    """Names and string subscripts used inside print(...) calls that look like a password, token or cookie."""
    secretive = re.compile(r"password|token|cookie", re.IGNORECASE)
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            for part in ast.walk(node):
                if isinstance(part, ast.Name) and secretive.search(part.id):
                    found.append(part.id)
                if isinstance(part, ast.Subscript) and isinstance(part.slice, ast.Constant) \
                        and secretive.search(str(part.slice.value)):
                    found.append(str(part.slice.value))
    return found


def test_smoke_pages_prints_no_secret():
    source = SMOKE_PAGES.read_text()
    assert secret_prints(source) == []
    assert secret_prints(source + '\nprint(config["admin_password"])\n')
    assert secret_prints(source + "\nprint(f'{user_cookie}')\n")
