"""proc_watch portal adapter: turns one listing page into entries. No network, no storage.

ASSUMED MARKUP (nobody has confirmed the real portal's structure; a person confirms it later and this file is
the only place to adjust):

    <table id="avis">
      <tr class="avis">
        <td class="ref">...</td> <td class="date">dd/mm/yyyy</td>
        <td class="titre"><a href="...">title</a></td> <td class="resume">...</td>
      </tr> ...
    </table>

Every byte of a page is untrusted data. The parser reads fixed fields into length-capped values and nothing else:
no instruction in a page is followed, `<base>`, `<meta>`, `<script>`, `<style>` and links outside `td.titre` are
ignored, and a link outside the allowed host is a rejected row. A row holding a NUL, a lone surrogate, a bidi
control or another control character is rejected and counted by error class, never stored. Cells may be written on one
line or pretty-printed: in a text cell, whitespace (space, tab, line feed, carriage return, no-break space) is
trimmed and collapsed to one space. In a link, outer whitespace is trimmed and any whitespace left inside rejects
the row.
The identity of an entry is its normalised link, never its reference.
"""
import re
import unicodedata
from datetime import date
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from modules.proc_watch.contract import (
    MAX_ENTRIES_PER_PAGE,
    EntryControlCharacter,
    EntryLinkRefused,
    EntryLinkShared,
    EntryMissingField,
    EntryRejected,
    EntryTooLong,
    PageDecodeFailed,
    PageStructureUnknown,
    ParsedPage,
    PortalEntry,
)
from modules.proc_watch.settings import WatchSettings

MAX_TITLE = 500
MAX_REFERENCE = 120
MAX_DATE_TEXT = 20
MAX_EXCERPT = 2000
MAX_LINK = 300

_BIDI = frozenset(chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))
_DATE = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")
_CELLS = {"ref", "date", "titre", "resume"}
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_WHITESPACE = " \t\n\r\xa0"  # trimmed around a value and collapsed to one space inside a text cell


# ---- public functions ---------------------------------------------------------------
def plan_urls(settings: WatchSettings) -> list[str]:
    """The listing URL with `?<page_param>=k` for k = 1..max_pages; [] when disabled or without a URL."""
    if not settings.enabled or not settings.listing_url:
        return []
    return [f"{settings.listing_url}?{settings.page_param}={k}" for k in range(1, settings.max_pages + 1)]


def normalise_link(url: str) -> str:
    """The identity of a publication: scheme and host lowercased, port 443 dropped, fragment dropped, dot
    segments resolved (`/a/../b` is `/b`), percent-encodings of unreserved characters decoded (`%41` is `A`) and
    the hex of the others uppercased (`%2f` is `%2F`). Only changes that cannot merge two different resources on
    a standard server are made: a trailing slash is neither added nor dropped and query parameters are never
    reordered, because those can name different resources (a duplicate pending item is harmless, a person
    rejects it). Raises EntryLinkRefused unless it is an https URL with a host, no userinfo and a port of None
    or 443."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise EntryLinkRefused() from exc
    if parts.scheme != "https" or not host or "@" in parts.netloc or port not in (None, 443):
        raise EntryLinkRefused()
    if ":" in host:
        host = f"[{host}]"
    query = "?" + parts.query if (parts.query or "?" in url.partition("#")[0]) else ""
    return f"https://{host.lower()}{_remove_dot_segments(_normalise_escapes(parts.path))}{query}"


def _normalise_escapes(path: str) -> str:
    def fix(match: re.Match) -> str:
        char = chr(int(match.group(1), 16))
        return char if char in _UNRESERVED else "%" + match.group(1).upper()
    return re.sub(r"%([0-9A-Fa-f]{2})", fix, path)


def _remove_dot_segments(path: str) -> str:
    """RFC 3986 section 5.2.4."""
    output: list[str] = []
    segments = path.split("/")
    for index, segment in enumerate(segments):
        last = index == len(segments) - 1
        if segment == ".":
            if last:
                output.append("")
        elif segment == "..":
            if len(output) > 1:
                output.pop()
            if last:
                output.append("")
        else:
            output.append(segment)
    return "/".join(output)


def parse_listing(body: bytes, page_url: str, allowed_host: str) -> ParsedPage:
    """Decode (strict UTF-8, BOM stripped) and parse one page. Raises PageDecodeFailed or PageStructureUnknown;
    a bad row never raises, it is counted in `ParsedPage.rejected` by error class name."""
    try:
        text = body.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise PageDecodeFailed() from exc
    return parse_text(text, page_url, allowed_host)


def parse_text(text: str, page_url: str, allowed_host: str) -> ParsedPage:
    """Parse already decoded text (line endings are normalised here). Same results as parse_listing."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    reader = _Reader()
    reader.feed(text)
    reader.close()
    if not reader.table_seen:
        raise PageStructureUnknown()
    builder = _Builder(page_url, allowed_host.lower())
    for row in reader.rows:
        builder.add(row)
    return ParsedPage(rows_seen=len(reader.rows), entries=builder.entries, rejected=builder.rejected)


# ---- reading the markup -------------------------------------------------------------
class _Row:
    def __init__(self) -> None:
        self.cells: dict[str, list[str]] = {}
        self.href: str | None = None


class _Reader(HTMLParser):
    """Collects the raw text of the four cells and the first `<a href>` of `td.titre` for each `tr.avis`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[_Row] = []
        self.table_seen = False
        self._depth = 0  # >0 while inside the first table#avis
        self._row: _Row | None = None
        self._cell: str | None = None
        self._skip = 0  # >0 inside script or style

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "table":
            if self._depth:
                self._depth += 1
            elif not self.table_seen and attributes.get("id") == "avis":
                self.table_seen = True
                self._depth = 1
        elif self._depth == 1:
            self._start_in_table(tag, attributes)

    def _start_in_table(self, tag, attributes):
        if tag == "tr":
            self._close_row()
            if "avis" in (attributes.get("class") or "").split():
                self._row = _Row()
        elif self._row is None:
            return
        elif tag == "td":
            names = [name for name in (attributes.get("class") or "").split() if name in _CELLS]
            self._cell = names[0] if names else None
            if self._cell and self._cell not in self._row.cells:
                self._row.cells[self._cell] = []
            elif self._cell:
                self._cell = None  # a repeated cell of the same kind: the first one wins
        elif tag == "a" and self._cell == "titre" and self._row.href is None and attributes.get("href") is not None:
            self._row.href = attributes["href"]
        elif tag == "br" and self._cell:
            self._row.cells[self._cell].append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag == "table" and self._depth:
            self._depth -= 1
            if self._depth == 0:
                self._close_row()
        elif tag == "td" and self._depth == 1:
            self._cell = None
        elif tag == "tr" and self._depth == 1:
            self._close_row()

    def handle_data(self, data):
        if self._row is not None and self._cell and not self._skip and self._depth == 1:
            self._row.cells[self._cell].append(data)

    def _close_row(self):
        if self._row is not None:
            self.rows.append(self._row)
        self._row = None
        self._cell = None

    def close(self):
        super().close()
        self._close_row()


# ---- building entries ---------------------------------------------------------------
def _clean(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).split())


def _visible(value: str) -> str:
    """The text without invisible (Unicode Cf) characters and whitespace: empty means there is nothing to read."""
    return "".join(c for c in value if unicodedata.category(c) != "Cf" and not c.isspace())


def _check_controls(value: str, *, in_link: bool = False) -> None:
    """Rejects NUL, lone surrogates, bidi controls and every other control character. In a text cell tab, line
    feed and carriage return are whitespace and pass; in a link no whitespace may remain."""
    for char in value:
        if char in _BIDI:
            raise EntryControlCharacter()
        category = unicodedata.category(char)
        if category == "Cs":
            raise EntryControlCharacter()
        if category == "Cc" and (in_link or char not in "\t\n\r"):
            raise EntryControlCharacter()
        if in_link and char.isspace():
            raise EntryControlCharacter()


class _Builder:
    def __init__(self, page_url: str, allowed_host: str) -> None:
        self._page_url = page_url
        self._host = allowed_host
        try:
            self._listing = normalise_link(page_url).partition("?")[0]
        except EntryLinkRefused:
            self._listing = None
        self._titles_by_link: dict[str, str] = {}
        self.entries: list[PortalEntry] = []
        self.rejected: dict[str, int] = {}
        self._cap_reported = False

    def add(self, row: _Row) -> None:
        if len(self.entries) >= MAX_ENTRIES_PER_PAGE:
            if not self._cap_reported:
                self._count("TooManyEntries")
                self._cap_reported = True
            return
        try:
            entry = self._build(row)
        except EntryRejected as exc:
            self._count(type(exc).__name__)
            return
        if entry is not None:
            self._titles_by_link[entry.link] = entry.title
            self.entries.append(entry)

    def _count(self, name: str) -> None:
        self.rejected[name] = self.rejected.get(name, 0) + 1

    def _build(self, row: _Row) -> PortalEntry | None:
        raw = {name: "".join(parts) for name, parts in row.cells.items()}
        href = row.href.strip(_WHITESPACE) if row.href is not None else None
        if href is not None:
            _check_controls(href, in_link=True)
        for value in raw.values():
            _check_controls(value)

        title = _clean(raw.get("titre", ""))
        if not _visible(title):
            raise EntryMissingField()
        if len(title) > MAX_TITLE:
            raise EntryTooLong()

        link = self._link(href)
        known = self._titles_by_link.get(link)
        if known is not None:
            if known != title:
                raise EntryLinkShared()
            return None  # the same publication listed twice on the page: the first row is kept

        reference = _clean(raw.get("ref", "")) or None
        if reference is not None and len(reference) > MAX_REFERENCE:
            raise EntryTooLong()
        date_text = _clean(raw.get("date", "")) or None
        if date_text is not None and len(date_text) > MAX_DATE_TEXT:
            raise EntryTooLong()
        excerpt = _clean(raw.get("resume", ""))[:MAX_EXCERPT] or None
        return PortalEntry(
            link=link, title=title, reference=reference, published_on_text=date_text,
            published_on=_parse_date(date_text), excerpt=excerpt)

    def _link(self, href: str | None) -> str:
        if href is None:
            raise EntryMissingField()
        try:
            absolute = urljoin(self._page_url, href)  # never `<base>`
            host = urlsplit(absolute).hostname
        except ValueError as exc:
            raise EntryLinkRefused() from exc
        if not host or host.lower() != self._host:
            raise EntryLinkRefused()
        link = normalise_link(absolute)
        # an invisible character, raw or percent-encoded, can make two links look identical to a person
        if any(unicodedata.category(c) == "Cf" for c in unquote(link.partition("//")[2].partition("/")[2])):
            raise EntryLinkRefused()
        if link.partition("?")[0] == self._listing:  # the listing page itself is not a publication
            raise EntryLinkRefused()
        if len(link) > MAX_LINK:
            raise EntryTooLong()
        return link


def _parse_date(text: str | None) -> date | None:
    match = _DATE.fullmatch(text or "")
    if not match:
        return None
    day, month, year = (int(group) for group in match.groups())
    if not 2000 <= year <= 2100:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None
