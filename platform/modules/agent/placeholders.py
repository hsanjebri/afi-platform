"""Placeholders: facts become tokens before a model sees them; a draft is checked, then displays go back.

Pure functions, no model, no LangGraph. Nothing here writes a value: a token stands for a display
chosen by code, and the delivered text is checked a second time, independently of the validator.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Iterable

from pydantic import BaseModel

from modules.agent.contract import (
    CLOSERS, MAX_DRAFT_CHARS, MAX_FACTS, OPENERS, SENTENCE_PUNCT, SIGN_CHARS, TOKEN_PATTERN, WHITESPACE_OK,
    AgentError, Fact, ToolSpec, alphabet_problems,
)

_LETTERS = frozenset({"Lu", "Ll", "Lt", "Lm", "Lo"})
_MARKS = frozenset({"Mn", "Mc", "Me"})
_INVISIBLE = frozenset({"Cf", "Cs", "Co", "Cn"})
_RUN_JOINERS = frozenset({".", ",", "/", ":", "-", "_"})
_GROUP_SPACES = frozenset({" ", " ", " "})
_PERCENTS = frozenset({"%", "‰"})
_TOKEN_RE = re.compile(TOKEN_PATTERN)
_AFTER_TOKEN = CLOSERS | SENTENCE_PUNCT
NBSP = " "


def is_numeric_char(ch: str) -> bool:
    """True for any character with a Unicode numeric value (ASCII, Arabic-Indic, full-width, fractions...)."""
    return unicodedata.numeric(ch, None) is not None


def is_invisible_char(ch: str) -> bool:
    """True for a character of category Cf, Cs, Co or Cn (zero-width, bidirectional controls, private, unassigned)."""
    return unicodedata.category(ch) in _INVISIBLE


def normalise_draft(text: str) -> str:
    """NFC, then each CRLF becomes LF."""
    return unicodedata.normalize("NFC", text).replace("\r\n", "\n")


def neutralise(text: str) -> str:
    """Remove the token brackets from a text so nobody can forge a token."""
    return text.replace("⟦", "(").replace("⟧", ")")


# ---------------------------------------------------------------------------------------------- spans


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    sign_ambiguous: bool = False


def _in_run(ch: str) -> bool:
    category = unicodedata.category(ch)
    return category in _LETTERS or category in _MARKS or ch in _RUN_JOINERS or is_numeric_char(ch)


def _ambiguous_before(text: str, start: int) -> bool:
    """The nearest non-whitespace character before `start`, on the same line, is a dash or a math symbol."""
    k = start - 1
    while k >= 0 and text[k] != "\n" and text[k].isspace():
        k -= 1
    if k < 0 or text[k] == "\n":
        return False
    return unicodedata.category(text[k]) in ("Pd", "Sm")


def find_spans(text: str) -> list[Span]:
    """Runs of letters, numeric characters and `. , / : - _` that hold a numeric character (rule: Placeholders)."""
    size = len(text)
    runs: list[list[int]] = []
    i = 0
    while i < size:
        if not _in_run(text[i]):
            i += 1
            continue
        j = i
        while j < size and _in_run(text[j]):
            j += 1
        if any(is_numeric_char(ch) for ch in text[i:j]):
            start, end = i, j
            while text[start] in _RUN_JOINERS:
                start += 1
            while text[end - 1] in _RUN_JOINERS:
                end -= 1
            runs.append([start, end])
        i = j
    merged: list[list[int]] = []
    for start, end in runs:
        if merged:
            prev = merged[-1]
            group = text[start:end]
            if (start - prev[1] == 1 and text[prev[1]] in _GROUP_SPACES and is_numeric_char(text[prev[1] - 1])
                    and len(group) == 3 and all(is_numeric_char(ch) for ch in group)):
                prev[1] = end
                continue
        merged.append([start, end])
    spans: list[Span] = []
    for start, end in merged:
        if end < size and text[end] in _PERCENTS:
            end += 1
        if start > 0 and text[start - 1] in SIGN_CHARS and (
                start == 1 or text[start - 2].isspace() or text[start - 2] in OPENERS):
            spans.append(Span(start - 1, end, False))
        else:
            spans.append(Span(start, end, _ambiguous_before(text, start)))
    return spans


# ---------------------------------------------------------------------------------------------- facts


@dataclass(frozen=True)
class Occurrence:
    """One call of `FactTable.issue`: the origin of a display, whether it made a new token or reused one."""
    token: str
    source: str
    tool: str | None
    path: str | None
    required: bool


class FactTable:
    """The facts of one run: one token per distinct display, numbered in order of first appearance."""

    def __init__(self) -> None:
        self._facts: list[Fact] = []
        self._by_display: dict[str, Fact] = {}
        self._by_token: dict[str, Fact] = {}
        self._occurrences: list[Occurrence] = []

    @property
    def facts(self) -> list[Fact]:
        return list(self._facts)

    def __len__(self) -> int:
        return len(self._facts)

    def __contains__(self, token: object) -> bool:
        return token in self._by_token

    def get(self, token: str) -> Fact | None:
        return self._by_token.get(token)

    @property
    def occurrences(self) -> list[Occurrence]:
        """Every origin of every token, in order of issue (a shared token keeps the origin of each call)."""
        return list(self._occurrences)

    def issue(self, display: str, *, kind: str, source: str, tool: str | None = None, path: str | None = None,
              value: Any = None, required: bool = False, sign_ambiguous: bool = False) -> Fact:
        fact = self._by_display.get(display)
        if fact is None:
            if len(self._facts) >= MAX_FACTS:
                raise AgentError("TooManyFacts")
            fact = Fact(token=f"⟦F{len(self._facts) + 1}⟧", display=display, kind=kind, source=source, tool=tool,
                        path=path, value=value, required=required)
            self._facts.append(fact)
            self._by_display[display] = fact
            self._by_token[fact.token] = fact
        elif required and not fact.required:
            fact.required = True
        if sign_ambiguous and not fact.sign_ambiguous:
            fact.sign_ambiguous = True
        self._occurrences.append(Occurrence(fact.token, source, tool, path, required))
        return fact


def mask_text(text: str, table: FactTable, source: str, *, tool: str | None = None, path: str | None = None,
              required: bool = False) -> str:
    """Replace every span of the text by its token; a user-typed token is neutralised first."""
    text = neutralise(text)
    out: list[str] = []
    last = 0
    for span in find_spans(text):
        display = text[span.start:span.end]
        fact = table.issue(display, kind="span", source=source, tool=tool, path=path, value=display,
                           required=required, sign_ambiguous=span.sign_ambiguous)
        out.append(text[last:span.start])
        out.append(fact.token)
        last = span.end
    out.append(text[last:])
    return "".join(out)


def format_value(value: Any, unit: str | None = None) -> str:
    """The display of a value: int `str`, Decimal `format(v, "f")`, float `repr`, ISO dates; unit after a U+00A0."""
    if isinstance(value, datetime):
        shown = value.isoformat()
    elif isinstance(value, date):
        shown = value.isoformat()
    elif isinstance(value, Decimal):
        shown = format(value, "f")
    elif isinstance(value, float):
        shown = repr(value)
    elif isinstance(value, int):
        shown = str(value)
    else:
        raise AgentError("UnsupportedValue")
    return shown if unit is None else f"{shown}{NBSP}{unit}"


def view_of(output: BaseModel, tool_spec: ToolSpec, table: FactTable) -> str:
    """The view of a tool output a model may see: field names and tokens only, in declaration order."""
    lines: list[str] = []
    _walk_model(output, "", 0, tool_spec, table, lines)
    return "\n".join(lines)


def _walk_model(model: BaseModel, prefix: str, depth: int, spec: ToolSpec, table: FactTable, lines: list[str]) -> None:
    for name in type(model).model_fields:
        path = f"{prefix}{name}"
        _walk_value(spec.view_names.get(path, name), getattr(model, name), path, depth, spec, table, lines)


def _walk_value(label: str, value: Any, path: str, depth: int, spec: ToolSpec, table: FactTable,
                lines: list[str]) -> None:
    pad = "  " * depth
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, BaseModel):
        lines.append(f"{pad}{label}:")
        _walk_model(value, f"{path}.", depth + 1, spec, table, lines)
    elif isinstance(value, (list, tuple)):
        lines.append(f"{pad}{label}:")
        for item in value:
            _walk_item(item, path, depth, spec, table, lines)
    else:
        lines.append(f"{pad}{label}: {_scalar(value, path, spec, table)}")


def _walk_item(item: Any, path: str, depth: int, spec: ToolSpec, table: FactTable, lines: list[str]) -> None:
    pad = "  " * depth
    if isinstance(item, Enum):
        item = item.value
    if isinstance(item, BaseModel):
        lines.append(f"{pad}•")
        _walk_model(item, f"{path}.", depth + 1, spec, table, lines)
    elif isinstance(item, (list, tuple)):
        lines.append(f"{pad}•")
        for sub in item:
            _walk_item(sub, path, depth + 1, spec, table, lines)
    else:
        lines.append(f"{pad}• {_scalar(item, path, spec, table)}")


def _scalar(value: Any, path: str, spec: ToolSpec, table: FactTable) -> str:
    required = path in spec.required_fields
    if value is None:
        return "absent"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, (int, float, Decimal)):
        fact = table.issue(format_value(value, spec.units.get(path)), kind="number", source="tool", tool=spec.name,
                           path=path, value=value, required=required)
        return fact.token
    if isinstance(value, (date, datetime)):
        fact = table.issue(format_value(value), kind="date", source="tool", tool=spec.name, path=path, value=value,
                           required=required)
        return fact.token
    if isinstance(value, str):
        if path in spec.opaque_fields:
            return table.issue(value, kind="identifier", source="tool", tool=spec.name, path=path, value=value,
                               required=required).token
        return mask_text(value, table, "tool", tool=spec.name, path=path, required=required)
    raise AgentError("UnsupportedOutput")


# ---------------------------------------------------------------------------------------------- problems


@dataclass(frozen=True)
class Problem:
    kind: str
    token: str | None = None


@dataclass(frozen=True)
class Validation:
    ok: bool
    problems: list[Problem] = field(default_factory=list)

    @property
    def kinds(self) -> list[str]:
        return list(dict.fromkeys(p.kind for p in self.problems))


def _is_letter(ch: str) -> bool:
    return unicodedata.category(ch) in _LETTERS


def _glue_problems(text: str, spans: list[tuple[int, int, str]]) -> list[Problem]:
    """V6 and V7 (also P4): nothing glued to a span, and a letter or a line break between two spans."""
    problems: list[Problem] = []
    size = len(text)
    for start, end, token in spans:
        i = start
        while i > 0 and text[i - 1] in OPENERS:
            i -= 1
        j = end
        while j < size and text[j] in _AFTER_TOKEN:
            j += 1
        if not (i == 0 or text[i - 1] in WHITESPACE_OK) or not (j == size or text[j] in WHITESPACE_OK):
            problems.append(Problem("glued_token", token))
    for (_, end, token), (start, _, _) in zip(spans, spans[1:]):
        between = text[end:start]
        if not any(_is_letter(ch) or ch == "\n" for ch in between):
            problems.append(Problem("adjacent_tokens", token))
    return problems


def _standin(text: str, spans: list[tuple[int, int, str]]) -> str:
    out: list[str] = []
    last = 0
    for start, end, _ in spans:
        out.append(text[last:start])
        out.append("X")
        last = end
    out.append(text[last:])
    return "".join(out)


def validate(draft: str, table: FactTable, required_tokens: Iterable[str] = ()) -> Validation:
    """V1 to V8 on the normalised draft; accepted only when no problem is found."""
    text = normalise_draft(draft)
    spans = [(m.start(), m.end(), m.group(0)) for m in _TOKEN_RE.finditer(text)]
    if not spans and not any(_is_letter(ch) for ch in text):
        return Validation(False, [Problem("blank")])
    if len(text) > MAX_DRAFT_CHARS:
        return Validation(False, [Problem("too_long")])
    problems = [Problem(kind) for kind in alphabet_problems(_standin(text, spans))]
    for token in dict.fromkeys(t for _, _, t in spans):
        if token not in table:
            problems.append(Problem("unknown_token", token))
    problems.extend(_glue_problems(text, spans))
    present = {t for _, _, t in spans}
    for token in required_tokens:
        if token not in present:
            problems.append(Problem("missing_required", token))
    return Validation(not problems, problems)


# ---------------------------------------------------------------------------------------------- render


@dataclass(frozen=True)
class RenderedSpan:
    start: int
    end: int
    token: str


@dataclass(frozen=True)
class Rendered:
    text: str = field(repr=False)
    spans: list[RenderedSpan]


def render(draft: str, table: FactTable) -> Rendered:
    """Put each fact's display back in place of its token; each span covers the whole display."""
    text = normalise_draft(draft)
    out: list[str] = []
    spans: list[RenderedSpan] = []
    size = 0
    last = 0
    for match in _TOKEN_RE.finditer(text):
        fact = table.get(match.group(0))
        if fact is None:
            raise AgentError("UnknownToken")
        before = text[last:match.start()]
        out.append(before)
        size += len(before)
        spans.append(RenderedSpan(size, size + len(fact.display), fact.token))
        out.append(fact.display)
        size += len(fact.display)
        last = match.end()
    out.append(text[last:])
    return Rendered("".join(out), spans)


def check_rendered(text: str, spans: list[RenderedSpan], table: FactTable) -> list[Problem]:
    """P1 to P4 on a delivered text; an empty list means it may be delivered."""
    problems: list[Problem] = []
    ordered = sorted(spans, key=lambda s: (s.start, s.end))
    last_end = 0
    for span in ordered:
        if span.start < last_end or span.end < span.start or span.end > len(text):
            return [Problem("bad_span", span.token)]
        last_end = span.end
    for span in ordered:
        fact = table.get(span.token)
        if fact is None:
            problems.append(Problem("unknown_token", span.token))
        elif text[span.start:span.end] != fact.display:
            problems.append(Problem("display_mismatch", span.token))
    triples = [(s.start, s.end, s.token) for s in ordered]
    problems.extend(Problem(kind) for kind in alphabet_problems(_standin(text, triples)))
    for found in find_spans(text):
        if not any(s.start <= found.start and found.end <= s.end for s in ordered):
            problems.append(Problem("span_outside_fact"))
            break
    problems.extend(_glue_problems(text, triples))
    return problems
