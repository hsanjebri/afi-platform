"""Docker-free checks of scripts/docker/smoke.sh and smoke_pages.py. The script is run only with --print-env and
--print-tag, which exit before any Docker call; otherwise its text is read."""

import ast
import contextlib
import importlib.util
import io
import os
import re
import subprocess
import threading
from email.message import EmailMessage, Message
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from ops_tests import test_docker_scripts as docker_stub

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


# --- teardown, guard, marker and environment file -------------------------------------------------------------

CREATING = re.compile(r'^\s*(sc (up|run)\b|"\$D" volume create\b|"\$ROOT/scripts/docker/build-images\.sh")')


def trap_problems(text: str) -> list[str]:
    lines = code_lines(text)
    traps = [i for i, line in enumerate(lines) if line.strip() == "trap teardown EXIT"]
    first = next((i for i, line in enumerate(lines) if CREATING.match(line)), None)
    if len(traps) != 1:
        return [f"expected one EXIT trap on teardown, found {len(traps)}"]
    if first is None or traps[0] > first:
        return ["the trap is installed after the first call that creates something"]
    return []


def test_teardown_trap_on_exit_is_installed_before_anything_is_created():
    text = SMOKE.read_text()
    assert trap_problems(text) == []
    # bad fixtures: no trap, a trap on another signal only, a trap installed after the start
    assert trap_problems(text.replace("trap teardown EXIT", "true"))
    assert trap_problems(text.replace("trap teardown EXIT", "trap teardown INT"))
    late = text.replace("trap teardown EXIT\n", "").replace('sc up -d --wait --wait-timeout 420 >"$LOG_FILE"',
                                                              'trap teardown EXIT\nsc up -d --wait --wait-timeout 420 >"$LOG_FILE"', 1)
    assert late != text and trap_problems(late)
    early_create = text.replace("trap teardown EXIT", "").replace(
        'step "images"', 'sc up -d\ntrap teardown EXIT\nstep "images"', 1)
    assert trap_problems(early_create)


def test_project_guard_exits_non_zero_and_comes_before_the_marker():
    text = SMOKE.read_text()
    lines = code_lines(text)
    shown = next(i for i, line in enumerate(lines) if line.strip() == 'echo "PROJECT EXISTS"')
    assert lines[shown + 1].strip() == "exit 1"
    create = next(i for i, line in enumerate(lines) if line.lstrip().startswith('"$D" volume create'))
    assert shown < create


def test_smoke_stops_on_an_existing_project_without_creating_or_removing_anything(tmp_path):
    env, log = docker_stub.make_stub(tmp_path / "client", ps_output="0123456789ab")
    before = scratch_entries()
    done = docker_stub.run(SMOKE, env, "--no-build")
    assert done.returncode == 1
    assert "PROJECT EXISTS" in done.stdout and done.stdout.strip().endswith("SMOKE KO: project guard")
    seen = [" ".join(c["args"][:2]) for c in docker_stub.calls(log)]
    assert "volume create" not in seen and not any(s.startswith("compose") for s in seen)
    assert scratch_entries() == before


def test_marker_carries_the_run_token_and_the_example_env_file_is_forced(tmp_path):
    seen = []
    for run_no in (1, 2):
        env, log = docker_stub.make_stub(tmp_path / f"client{run_no}", fail=["volume create"])
        env["AFI_ENV_FILE"] = "/elsewhere/caller.env"  # the caller's value must not reach phase A
        done = docker_stub.run(SMOKE, env, "--no-build")
        assert done.returncode == 1 and "SMOKE KO: project guard" in done.stdout
        project = re.search(r"smoke project: (afi-smoke-[0-9a-f]{8})", done.stdout).group(1)
        marker = next(c for c in docker_stub.calls(log) if c["args"][:2] == ["volume", "create"])
        labels = [a for a in marker["args"] if a.startswith("afi.smoke.token=")]
        assert len(labels) == 1 and re.fullmatch(r"afi\.smoke\.token=[0-9a-f]{32}", labels[0])
        assert marker["args"][-1] == f"{project}-smoke-marker"
        assert marker["env"]["AFI_ENV_FILE"] == ".env.example"
        seen.append((project, labels[0]))
    assert seen[0][0] != seen[1][0] and seen[0][1] != seen[1][1]  # a fresh token and project every run


def test_environment_file_is_forced_to_the_example_whatever_the_caller_sets():
    assert run_print_env(AFI_ENV_FILE="/elsewhere/caller.env")["AFI_ENV_FILE"] == ".env.example"
    text = SMOKE.read_text()
    assert [line for line in code_lines(text) if line.startswith("AFI_ENV_FILE=")][0] == 'AFI_ENV_FILE=".env.example"'
    assert "AFI_ENV_FILE:-" not in text and "${AFI_ENV_FILE" not in text


def test_every_compose_call_passes_an_env_file():
    text = SMOKE.read_text()
    calls = [line for line in code_lines(text) if COMPOSE_WORD.search(line) and not is_hint(line)]
    assert len(calls) == 1 and calls[0].lstrip().startswith("sc()")  # the one place a compose call is made
    assert "--env-file .env.example" in calls[0]
    hints = [line for line in code_lines(text) if COMPOSE_WORD.search(line) and is_hint(line)]
    assert all("--env-file .env.example" in line for line in hints)
    # bad fixture: the env file dropped from the wrapper
    broken = text.replace(' --env-file .env.example "$@"', ' "$@"', 1)
    assert broken != text and "--env-file" not in [line for line in code_lines(broken) if line.startswith("sc()")][0]


# --- the page checker does not follow redirects ----------------------------------------------------------------

class _Redirecting(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/start":
            self.send_response(302)
            self.send_header("Location", "/final")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_response(200)
            self.send_header("Content-Length", "5")
            self.end_headers()
            self.wfile.write(b"final")

    def log_message(self, *args):
        pass


def test_page_request_does_not_follow_a_redirect_unless_asked():
    module = load_pages_module()
    server = HTTPServer(("127.0.0.1", 0), _Redirecting)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/start"
        status, headers, _ = module._request(url, follow=False)
        assert status == 302 and headers.get("Location") == "/final"
        assert module._request(url, follow=True)[0] == 200
    finally:
        server.shutdown()
        server.server_close()


def _invitation_mail(link: str, to: str = "u@example.com") -> bytes:
    message = EmailMessage()
    message["To"] = to
    message["From"] = "smoke@example.test"
    message["Subject"] = "Invitation"
    message.set_content(f"Open {link} to accept.")
    return bytes(message)


def _drive_run(module, inbox_messages, *, web_html='<main data-testid="invitation-page">Invitation</main>',
               invitation_answer='{"delivery": "sent", "token": null, "link": null}'):
    """Runs the checker with a fake network. Returns (result, web calls, accept bodies, printed lines)."""
    session = Message()
    session["Set-Cookie"] = "afi_session=tok; Path=/"
    challenge = Message()
    challenge["Set-Cookie"] = "afi_challenge=chal; Path=/auth; HttpOnly"
    web_calls, accepted = [], []

    def fake_request(url, *, body=None, cookie=None, follow=True):
        if url.startswith(module.WEB):
            web_calls.append((url, follow))
            return 200, Message(), web_html
        if url.endswith("/auth/login") and body["email"] == "a@example.com":
            return 202, challenge, '{"step": "enrol", "expires_at": "2030-01-01T00:00:00Z"}'
        if url.endswith("/auth/enrolment") and body is None:
            return 200, Message(), '{"secret": "JBSWY3DPEHPK3PXP", "otpauth_uri": "x", "account": "a", "issuer": "i"}'
        if url.endswith("/auth/enrolment"):
            return 200, session, ""
        if url.endswith("/admin/invitations"):
            return 201, Message(), invitation_answer
        if url.endswith("/auth/invitations/accept"):
            accepted.append(body)
            return 201, Message(), ""
        return 200, session, ""

    module._request = fake_request
    module.INBOX_WAIT_S = 0
    config = {"admin_email": "a@example.com", "admin_password": "x", "user_email": "u@example.com",
              "user_password": "y", "texts": {"rassed": ["T"], "ar_rassed": ["T"], "dalila": ["D"],
                                              "invitation": ["Invitation"]}}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = module.run(config, inbox=lambda: inbox_messages)
    return result, web_calls, accepted, out.getvalue().splitlines()


def test_every_page_fetch_of_the_run_passes_follow_false():
    module = load_pages_module()
    link = f"{module.WEB}/fr/invitation#abc"
    _, web_calls, _, _ = _drive_run(module, [_invitation_mail(link)])
    assert len(web_calls) == 5
    assert all(follow is False for _, follow in web_calls)


def test_invitation_link_comes_from_the_email():
    module = load_pages_module()
    link = f"{module.WEB}/fr/invitation#abc"
    _, web_calls, accepted, lines = _drive_run(module, [_invitation_mail(link)])
    assert web_calls[0] == (f"{module.WEB}/fr/invitation", False)
    assert [body["token"] for body in accepted] == ["abc"]
    assert "PASS invitation e-mail received" in lines and "PASS invitation accepted" in lines
    assert not any("abc" in line for line in lines)

    for inbox in ([], [_invitation_mail("http://web:3001/fr/invitation#abc")],
                  [_invitation_mail("http://localhost:3000/fr/invitation#abc")],
                  [_invitation_mail(f"{module.WEB}/fr/invitation")],
                  [_invitation_mail(link, to="other@example.com")]):
        result, web_calls, accepted, lines = _drive_run(module, inbox)
        assert result is False and web_calls == [] and accepted == []
        assert lines[-1].startswith("FAIL invitation e-mail received")


def test_run_stops_when_the_invitation_response_holds_a_link_or_is_not_sent():
    module = load_pages_module()
    mail = [_invitation_mail(f"{module.WEB}/fr/invitation#abc")]
    for answer in ('{"delivery": "sent", "token": "t", "link": null}',
                   '{"delivery": "sent", "token": null, "link": "l"}',
                   '{"delivery": "failed", "token": "t", "link": "l"}'):
        result, web_calls, accepted, lines = _drive_run(module, mail, invitation_answer=answer)
        assert result is False and web_calls == [] and accepted == []
        assert lines[-1].startswith("FAIL invitation created")


def test_marker_inventory_counts_chart_elements_inside_the_marker_only():
    inventory = load_pages_module().marker_inventory
    html = (
        '<html><body><svg><rect/><text>outside</text></svg>'
        '<script>self.__next_f.push(["<text data-testid=\\"overrun-108\\">+9 j</text>"])</script>'
        '<div data-testid="rassed-dashboard">'
        '<template><svg><rect></rect></svg></template>'
        '<figure data-testid="chart-timeline"><svg><rect></rect><rect></rect><path d="M0"></path>'
        '<text data-testid="overrun-108"> +3   j </text><template><rect></rect></template></svg></figure>'
        '<p data-testid="ledger-total">21 lots</p>'
        '</div><svg><circle></circle></svg></body></html>'
    )
    found = inventory(html, "rassed-dashboard")
    assert set(found) == {"chart-timeline", "overrun-108", "ledger-total"}
    timeline = found["chart-timeline"]
    assert (timeline.counts["svg"], timeline.counts["rect"], timeline.counts["path"], timeline.counts["text"]) \
        == (1, 2, 1, 1)
    assert timeline.counts["circle"] == 0 and timeline.counts["polyline"] == 0
    assert found["overrun-108"].text == "+3 j" and found["overrun-108"].counts["text"] == 1
    assert found["ledger-total"].text == "21 lots"
    # no marker, or only a serialized payload: nothing is found
    assert inventory("<body><p data-testid=\"ledger-total\">21</p></body>", "rassed-dashboard") == {}
    assert inventory('<body><script>"data-testid":"rassed-dashboard"</script></body>', "rassed-dashboard") == {}
