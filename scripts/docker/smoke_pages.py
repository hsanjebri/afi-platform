"""Vérification des deux produits par le smoke : connexion, invitation, pages rendues.

Ce fichier est envoyé sur l'entrée standard de `python -` dans le conteneur api, précédé de deux lignes
(`import json` et `SMOKE_CONFIG = json.loads(...)`). Les identifiants ne passent jamais sur une ligne de
commande. Il n'affiche que des lignes PASS et FAIL, jamais un jeton, un mot de passe ou un cookie.
`rendered_has_marker` est importable par chemin : le code d'exécution est sous `if __name__ == "__main__"`.
"""
import email
import json
import re
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email import policy
from html.parser import HTMLParser
from urllib.parse import urlsplit

API = "http://127.0.0.1:8000"
WEB = "http://web:3000"
TIMEOUT_S = 10
SINK_HOST = "127.0.0.1"
SINK_PORT = 2525
INBOX_WAIT_S = 10
INVITATION_PATH = "/fr/invitation"
IGNORED = frozenset({"script", "style", "template"})
VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"})


class _MarkerParser(HTMLParser):
    """Collects the text of elements carrying the wanted data-testid, outside script, style and template."""

    def __init__(self, testid: str) -> None:
        super().__init__(convert_charrefs=True)
        self.testid = testid
        self.ignored_depth = 0
        self.stack: list[tuple[str, bool]] = []  # (tag, is a marker element)
        self.marker_depth = 0
        self.found = False
        self.texts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in IGNORED:
            self.ignored_depth += 1
            return
        if self.ignored_depth or tag in VOID:
            return
        is_marker = dict(attrs).get("data-testid") == self.testid
        if is_marker:
            self.found = True
            self.marker_depth += 1
        self.stack.append((tag, is_marker))

    def handle_startendtag(self, tag, attrs):
        if tag in IGNORED or self.ignored_depth or tag in VOID:
            return
        if dict(attrs).get("data-testid") == self.testid:
            self.found = True

    def handle_endtag(self, tag):
        if tag in IGNORED:
            self.ignored_depth = max(0, self.ignored_depth - 1)
            return
        if self.ignored_depth or tag in VOID:
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                for _, was_marker in self.stack[index:]:
                    if was_marker:
                        self.marker_depth -= 1
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.marker_depth and not self.ignored_depth:
            self.texts.append(data)


def rendered_has_marker(html: str, testid: str, texts: list[str]) -> bool:
    """True when an element with this data-testid is in the rendered markup (script, style and template are
    ignored) and its text holds every expected text. An empty element, or an empty text list with an empty
    element, is false."""
    parser = _MarkerParser(testid)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return False
    content = " ".join(" ".join(parser.texts).split())
    if not parser.found or not content:
        return False
    return all(" ".join(text.split()) in content for text in texts)


COUNTED = ("svg", "rect", "path", "line", "polyline", "circle", "text")


@dataclass
class Inventory:
    """What one nested data-testid element holds: counts of chart tags (itself included) and its text."""
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(COUNTED, 0))
    texts: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return " ".join(" ".join(self.texts).split())


class _InventoryParser(HTMLParser):
    """Inside the marker element only (script, style and template ignored), records for each nested data-testid
    the chart tags and the text it contains."""

    def __init__(self, testid: str) -> None:
        super().__init__(convert_charrefs=True)
        self.testid = testid
        self.ignored_depth = 0
        self.stack: list[tuple[str, bool, str | None]] = []  # (tag, is the marker, nested testid)
        self.marker_depth = 0
        self.found: dict[str, Inventory] = {}

    def _active(self) -> list[Inventory]:
        return [self.found[name] for _, _, name in self.stack if name is not None]

    def _open(self, tag, attrs, closed: bool) -> None:
        testid = dict(attrs).get("data-testid")
        is_marker = testid == self.testid
        nested = testid if testid and self.marker_depth and not is_marker else None
        if nested is not None:
            self.found.setdefault(nested, Inventory())
        if not closed:
            self.stack.append((tag, is_marker, nested))
            if is_marker:
                self.marker_depth += 1
        elif nested is not None:
            self.stack.append((tag, False, nested))
        if self.marker_depth and tag in COUNTED:
            for inventory in self._active():
                inventory.counts[tag] += 1
        if closed and nested is not None:
            self.stack.pop()

    def handle_starttag(self, tag, attrs):
        if tag in IGNORED:
            self.ignored_depth += 1
        elif not self.ignored_depth and tag not in VOID:
            self._open(tag, attrs, closed=False)

    def handle_startendtag(self, tag, attrs):
        if tag not in IGNORED and not self.ignored_depth and tag not in VOID:
            self._open(tag, attrs, closed=True)

    def handle_endtag(self, tag):
        if tag in IGNORED:
            self.ignored_depth = max(0, self.ignored_depth - 1)
            return
        if self.ignored_depth or tag in VOID:
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                self.marker_depth -= sum(1 for _, was_marker, _ in self.stack[index:] if was_marker)
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.marker_depth and not self.ignored_depth:
            for inventory in self._active():
                inventory.texts.append(data)


def marker_inventory(html: str, testid: str) -> dict[str, Inventory]:
    """Nested data-testid value -> chart tag counts and text, for the elements inside the marker element only."""
    parser = _InventoryParser(testid)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return {}
    return parser.found


def _inventory_problem(html: str, testid: str, nested: list[str], atleast: dict[str, dict[str, int]],
                       contains: dict[str, str]) -> str:
    """Empty when every nested testid is present with its minimum tag counts and known text."""
    found = marker_inventory(html, testid)
    missing = [name for name in nested if name not in found]
    if missing:
        return "nested test ids absent: " + ", ".join(missing)
    for name, minimums in atleast.items():
        for tag, count in minimums.items():
            if found[name].counts[tag] < count:
                return f"{name} holds too few {tag}"
    for name, text in contains.items():
        if text not in found[name].text:
            return f"{name} does not show its known value"
    return ""


NESTED = ["chart-timeline", "chart-signed", "chart-durations", "chart-plan-gap", "watchlist", "ledger-total",
          "overrun-108"]
AT_LEAST = {"chart-timeline": {"svg": 1, "rect": 1, "text": 1}, "chart-signed": {"svg": 1, "polyline": 1}}
KNOWN = {"ledger-total": "21", "overrun-108": "3"}


WEB_SESSION_COOKIE = "afi_web_session"  # must equal SESSION_COOKIE in web/lib/auth/cookie.ts


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _request(url: str, *, body: dict | None = None, cookie: str | None = None, follow: bool = True):
    """Returns (status, headers, text). A refused status is returned, not raised."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if cookie:
        request.add_header("Cookie", cookie)
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_S) as response:
            return response.status, response.headers, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read().decode("utf-8", "replace")


def _cookie_named(headers, wanted: str) -> str | None:
    for value in headers.get_all("Set-Cookie") or []:
        pair = value.split(";", 1)[0]
        name, _, content = pair.partition("=")
        if name == wanted and content:
            return pair
    return None


def _session_cookie(headers) -> str | None:
    return _cookie_named(headers, "afi_session")


def _login(email_address: str, password: str) -> str | None:
    status, headers, _ = _request(f"{API}/auth/login", body={"email": email_address, "password": password})
    return _session_cookie(headers) if status == 200 else None


def _login_super_admin(email_address: str, password: str) -> str | None:
    """Password step (202 with a challenge cookie), first-time enrolment, then the code that opens the session."""
    from modules.identity import totp  # imported here: only the api container has the platform on its path

    status, headers, body = _request(f"{API}/auth/login", body={"email": email_address, "password": password})
    challenge = _cookie_named(headers, "afi_challenge")
    if status != 202 or challenge is None:
        return None
    try:
        step = json.loads(body)["step"]
    except (ValueError, KeyError, TypeError):
        return None
    if step != "enrol":
        return None
    status, _, body = _request(f"{API}/auth/enrolment", cookie=challenge)
    if status != 200:
        return None
    try:
        key = totp.from_base32(json.loads(body)["secret"])
    except (ValueError, KeyError, TypeError):
        return None
    code = totp.hotp(key, totp.step_of(datetime.now(timezone.utc)))
    status, headers, _ = _request(f"{API}/auth/enrolment", body={"code": code}, cookie=challenge)
    return _session_cookie(headers) if status in (200, 201) else None


class _SinkHandler(socketserver.StreamRequestHandler):
    """Just enough SMTP to receive the invitation e-mail: no authentication, no TLS."""

    def _say(self, line: str) -> None:
        self.wfile.write(line.encode() + b"\r\n")

    def handle(self):
        self._say("220 smoke sink")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            verb = line.decode("ascii", "replace").strip().upper()[:4]
            if verb == "DATA":
                self._say("354 go ahead")
                lines = []
                while True:
                    chunk = self.rfile.readline()
                    if not chunk or chunk in (b".\r\n", b".\n"):
                        break
                    lines.append(chunk[1:] if chunk.startswith(b"..") else chunk)
                self.server.messages.append(b"".join(lines))
                self._say("250 queued")
            elif verb == "QUIT":
                self._say("221 bye")
                return
            else:
                self._say("250 ok")


class _Sink(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address):
        super().__init__(address, _SinkHandler)
        self.messages: list[bytes] = []


def _body_text(raw) -> str:
    message = email.message_from_bytes(raw if isinstance(raw, bytes) else raw.encode(), policy=policy.default)
    part = message.get_body(preferencelist=("plain", "html"))
    return part.get_content() if part is not None else ""


def _recipient_matches(raw, address: str) -> bool:
    message = email.message_from_bytes(raw if isinstance(raw, bytes) else raw.encode(), policy=policy.default)
    return address.lower() in str(message.get("To", "")).lower()


def _wait_for_invitation(inbox, address: str) -> str | None:
    """The one message to the invited address, within INBOX_WAIT_S; returns its body text."""
    deadline = time.monotonic() + INBOX_WAIT_S
    while True:
        mine = [raw for raw in inbox() if _recipient_matches(raw, address)]
        if len(mine) == 1:
            return _body_text(mine[0])
        if len(mine) > 1 or time.monotonic() >= deadline:
            return None
        time.sleep(0.2)


def _invitation_link(text: str) -> str | None:
    """The e-mailed URL that points at the invitation page of the web app (same host and port as WEB), or None."""
    prefix = f"{WEB}{INVITATION_PATH}#"
    for url in re.findall(r"https?://[^\s<>\"']+", text):
        if url.startswith(prefix) and len(url) > len(prefix):
            return url
    return None


def _check(name: str, ok: bool, reason: str = "") -> bool:
    print(f"PASS {name}" if ok else f"FAIL {name}: {reason}")
    return ok


def run(config: dict, *, inbox=None) -> bool:
    sink = None
    if inbox is None:
        sink = _Sink((SINK_HOST, SINK_PORT))
        threading.Thread(target=sink.serve_forever, daemon=True).start()
        inbox = lambda: list(sink.messages)  # noqa: E731
    try:
        return _run(config, inbox)
    finally:
        if sink is not None:
            sink.shutdown()
            sink.server_close()


def _run(config: dict, inbox) -> bool:
    texts = config["texts"]
    admin_cookie = _login_super_admin(config["admin_email"], config["admin_password"])
    if not _check("sign-in super admin", admin_cookie is not None, "login or enrolment refused"):
        return False

    status, _, body = _request(
        f"{API}/admin/invitations",
        body={"email": config["user_email"], "roles": ["procurement_officer", "dalila_admin"]},
        cookie=admin_cookie,
    )
    try:
        answer = json.loads(body) if status == 201 else {}
    except ValueError:
        answer = {}
    delivered = isinstance(answer, dict) and answer.get("delivery") == "sent" \
        and answer.get("token") is None and answer.get("link") is None
    if not _check("invitation created", delivered, f"status {status} or delivery not sent, or a link was returned"):
        return False

    text = _wait_for_invitation(inbox, config["user_email"])
    link = _invitation_link(text) if text is not None else None
    if not _check("invitation e-mail received", link is not None,
                  "no single message, or no link to the invitation page of the web app"):
        return False
    page_url, _, invitation_secret = link.partition("#")

    status, _, html = _request(page_url, follow=False)
    if not _check("invitation page served",
                  status == 200 and rendered_has_marker(html, "invitation-page", texts["invitation"]),
                  f"status {status} or marker and title absent from the rendered body"):
        return False

    status, _, _ = _request(
        f"{API}/auth/invitations/accept",
        body={"token": invitation_secret, "display_name": "Smoke User", "password": config["user_password"]},
    )
    if not _check("invitation accepted", status == 201, f"status {status}"):
        return False
    user_cookie = _login(config["user_email"], config["user_password"])
    if not _check("sign-in invited user", user_cookie is not None, "login refused"):
        return False

    # The web app keeps the identity token in a cookie of its own (web/lib/auth/cookie.ts); the API's cookie
    # name is not accepted by the web proxy. Redirects are not followed: a 200 must be the page itself,
    # not the sign-in page reached through a redirect.
    web_cookie = f"{WEB_SESSION_COOKIE}={user_cookie.partition('=')[2]}"
    ok = True
    status, _, html = _request(f"{WEB}/fr/rassed", cookie=web_cookie, follow=False)
    ok &= _check("rassed page status", status == 200, f"status {status}")
    problem = _inventory_problem(html, "rassed-dashboard", NESTED, AT_LEAST, KNOWN) if status == 200 else "no page"
    ok &= _check("rassed page rendered with data",
                 status == 200 and rendered_has_marker(html, "rassed-dashboard", texts["rassed"]) and not problem,
                 problem or "marker or texts absent from the rendered body")
    status, _, html = _request(f"{WEB}/ar/rassed", cookie=web_cookie, follow=False)
    ok &= _check("ar rassed page status", status == 200, f"status {status}")
    problem = _inventory_problem(html, "rassed-dashboard", NESTED, AT_LEAST, KNOWN) if status == 200 else "no page"
    ok &= _check("ar rassed page rendered with data",
                 status == 200 and 'dir="rtl"' in html
                 and rendered_has_marker(html, "rassed-dashboard", texts["ar_rassed"]) and not problem,
                 problem or "direction, marker or texts absent from the rendered body")
    status, _, html = _request(f"{WEB}/fr/dalila", cookie=web_cookie, follow=False)
    ok &= _check("dalila page status", status == 200, f"status {status}")
    ok &= _check("dalila page rendered",
                 status == 200 and rendered_has_marker(html, "dalila-page", texts["dalila"]),
                 "marker or text absent from the rendered body")
    status, headers, _ = _request(f"{WEB}/fr/rassed", follow=False)
    ok &= _check("rassed page without session redirects", 300 <= status < 400 and bool(headers.get("Location")),
                 f"status {status}")
    return ok


if __name__ == "__main__":
    # SMOKE_CONFIG is defined by the two lines placed before this file on stdin.
    sys.exit(0 if run(SMOKE_CONFIG) else 1)  # noqa: F821
