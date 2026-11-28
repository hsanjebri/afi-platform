"""HTML extraction: the visible text that would be indexed, and the whole decoded document for the gate.

Standard library only. The page is parsed as data: nothing is executed, fetched or followed (no script, no
external entity, no linked resource, no meta refresh), and the extractor emits no log record. Errors carry a
reason class only, never a byte of the page.
"""

from __future__ import annotations

import codecs
import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser

CHARSET_SNIFF_BYTES = 2048

_SKIPPED_TAGS = frozenset(
    {"script", "style", "noscript", "template", "svg", "iframe", "object", "head"}
)
_VOID_TAGS = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
        "track", "wbr",
    }
)
_BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "blockquote", "body", "caption", "dd", "details", "dialog", "div",
        "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5",
        "h6", "header", "hgroup", "hr", "html", "li", "main", "nav", "ol", "p", "pre", "section", "summary",
        "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul", "center", "menu", "dir", "option",
    }
)

_WHITESPACE = re.compile(r"\s+")
_STYLE_SPACE = re.compile(r"\s+")
_HIDDEN_STYLE = re.compile(
    r"(?:^|;)(?:display:none|visibility:hidden|font-size:0(?:\.0*)?(?:[a-z%]*)(?=[;!]|$)|opacity:0(?:\.0*)?(?=[;!]|$))"
)
_META_TAG = re.compile(rb"<meta\b[^>]*>?", re.IGNORECASE)
_META_CHARSET = re.compile(rb"charset\s*=\s*[\"']?\s*([A-Za-z0-9_.:\-]+)", re.IGNORECASE)
_CONTENT_TYPE_CHARSET = re.compile(r"charset\s*=\s*[\"']?\s*([A-Za-z0-9_.:\-]+)", re.IGNORECASE)

_BOMS: tuple[tuple[bytes, str], ...] = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


class HtmlExtractFailed(Exception):
    """Extraction refused; `reason` is `too_large` or `extract_failed`. Carries no page content."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class HtmlText:
    visible: str
    source: str


def _usable_codec(name: str | None) -> str | None:
    """A text codec name, or None when the label is unknown or not a text encoding."""
    if not name:
        return None
    try:
        info = codecs.lookup(name)
    except (LookupError, ValueError):
        return None
    if not getattr(info, "_is_text_encoding", True):
        return None
    if info.name in ("utf-8", "utf-8-sig"):
        return "utf-8-sig"
    return info.name


def _choose_encoding(body: bytes, content_type: str | None) -> str:
    if content_type:
        match = _CONTENT_TYPE_CHARSET.search(content_type)
        if match:
            found = _usable_codec(match.group(1))
            if found:
                return found
    for bom, name in _BOMS:
        if body.startswith(bom):
            return name
    head = body[:CHARSET_SNIFF_BYTES]
    for tag in _META_TAG.finditer(head):
        match = _META_CHARSET.search(tag.group(0))
        if match:
            found = _usable_codec(match.group(1).decode("ascii", "replace"))
            # A page declaring a UTF-16/32 charset inside ASCII-compatible bytes is read as UTF-8.
            if found and not found.startswith(("utf-16", "utf-32")):
                return found
            if found:
                return "utf-8-sig"
    return "utf-8-sig"


def _decode(body: bytes, content_type: str | None) -> str:
    encoding = _choose_encoding(body, content_type)
    try:
        text = body.decode(encoding, errors="replace")
    except Exception:  # noqa: BLE001 - any codec failure falls back to UTF-8 by rule
        text = body.decode("utf-8-sig", errors="replace")
    return text.replace("\x00", "")


def _is_hidden(attrs: list[tuple[str, str | None]]) -> bool:
    for name, value in attrs:
        if name == "hidden":
            return True
        if name == "aria-hidden" and value is not None and value.strip().lower() == "true":
            return True
        if name == "style" and value:
            compact = _STYLE_SPACE.sub("", value).lower()
            if _HIDDEN_STYLE.search(compact):
                return True
    return False


class _VisibleTextParser(HTMLParser):
    """Collects text outside skipped and hidden elements. Linear: each tag is pushed and popped at most once."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[tuple[str, bool]] = []
        self._open: dict[str, int] = {}
        self._suppressed = 0
        self.paragraphs: list[list[list[str]]] = [[[]]]

    # structure helpers
    def _new_paragraph(self) -> None:
        if self.paragraphs[-1] != [[]]:
            self.paragraphs.append([[]])

    def _new_line(self) -> None:
        self.paragraphs[-1].append([])

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            if not self._suppressed:
                self._new_line()
            return
        if tag in _BLOCK_TAGS and not self._suppressed:
            self._new_paragraph()
        if tag in _VOID_TAGS:
            return
        suppress = tag in _SKIPPED_TAGS or _is_hidden(attrs)
        self._stack.append((tag, suppress))
        self._open[tag] = self._open.get(tag, 0) + 1
        if suppress:
            self._suppressed += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "br":
            if not self._suppressed:
                self._new_line()
            return
        if tag in _BLOCK_TAGS and not self._suppressed:
            self._new_paragraph()

    def handle_endtag(self, tag: str) -> None:
        if self._open.get(tag, 0) <= 0:
            return
        while self._stack:
            name, suppress = self._stack.pop()
            self._open[name] -= 1
            if suppress:
                self._suppressed -= 1
            if name == tag:
                break
        if tag in _BLOCK_TAGS and not self._suppressed:
            self._new_paragraph()

    def handle_data(self, data: str) -> None:
        if not self._suppressed:
            self.paragraphs[-1][-1].append(data)


def _render(paragraphs: list[list[list[str]]]) -> str:
    rendered: list[str] = []
    for lines in paragraphs:
        kept = []
        for pieces in lines:
            line = _WHITESPACE.sub(" ", "".join(pieces)).strip()
            if line:
                kept.append(line)
        if kept:
            rendered.append("\n".join(kept))
    return "\n\n".join(rendered)


def extract_html(body: bytes, content_type: str | None, max_text_chars: int) -> HtmlText:
    """Decode `body` and return the visible text and the source text for the gate.

    `source` is the whole decoded body, a newline, and the entity-unescaped copy of it. `visible` over
    `max_text_chars` raises `HtmlExtractFailed("too_large")`; any other failure raises `extract_failed`.
    """
    try:
        decoded = _decode(body, content_type)
        parser = _VisibleTextParser()
        parser.feed(decoded)
        parser.close()
        visible = _render(parser.paragraphs)
        source = decoded + "\n" + html.unescape(decoded)
    except Exception:  # noqa: BLE001 - reason class only, never the page content
        raise HtmlExtractFailed("extract_failed") from None
    if len(visible) > max_text_chars:
        raise HtmlExtractFailed("too_large")
    return HtmlText(visible=visible, source=source)
