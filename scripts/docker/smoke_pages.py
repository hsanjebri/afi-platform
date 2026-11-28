"""Vérification des deux produits par le smoke : connexion, invitation, pages rendues.

Ce fichier est envoyé sur l'entrée standard de `python -` dans le conteneur api, précédé de deux lignes
(`import json` et `SMOKE_CONFIG = json.loads(...)`). Les identifiants ne passent jamais sur une ligne de
commande. Il n'affiche que des lignes PASS et FAIL, jamais un jeton, un mot de passe ou un cookie.
`rendered_has_marker` est importable par chemin : le code d'exécution est sous `if __name__ == "__main__"`.
"""
import json
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from html.parser import HTMLParser

API = "http://127.0.0.1:8000"
WEB = "http://web:3000"
TIMEOUT_S = 10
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


def _session_cookie(headers) -> str | None:
    for value in headers.get_all("Set-Cookie") or []:
        pair = value.split(";", 1)[0]
        name, _, token = pair.partition("=")
        if name == "afi_session" and token:
            return pair
    return None


def _login(email: str, password: str) -> str | None:
    status, headers, _ = _request(f"{API}/auth/login", body={"email": email, "password": password})
    return _session_cookie(headers) if status == 200 else None


def _check(name: str, ok: bool, reason: str = "") -> bool:
    print(f"PASS {name}" if ok else f"FAIL {name}: {reason}")
    return ok


def run(config: dict) -> bool:
    texts = config["texts"]
    admin_cookie = _login(config["admin_email"], config["admin_password"])
    if not _check("sign-in super admin", admin_cookie is not None, "login refused"):
        return False

    status, _, body = _request(
        f"{API}/admin/invitations",
        body={"email": config["user_email"], "roles": ["procurement_officer", "dalila_admin"]},
        cookie=admin_cookie,
    )
    token = None
    if status == 201:
        try:
            token = json.loads(body)["token"]
        except (ValueError, KeyError):
            token = None
    if not _check("invitation created", token is not None, f"status {status}"):
        return False

    status, _, _ = _request(
        f"{API}/auth/invitations/accept",
        body={"token": token, "display_name": "Smoke User", "password": config["user_password"]},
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
