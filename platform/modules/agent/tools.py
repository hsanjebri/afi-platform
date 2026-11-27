"""agent tools: parse candidate values from facts, bind them by code, call a tool.

A tool argument is never written by a model: code parses candidates out of the user's facts and a
model may only pick one of them by token.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from types import UnionType
from typing import Any, Callable, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError
from pydantic.fields import FieldInfo

from modules.agent.contract import MAX_CANDIDATES, NONE_OPTION, Fact, ToolSpec

# A user fact whose sign is ambiguous (rule 13) carries this marker in `Fact.value`; it never parses
# as `int` or `Decimal`.
SIGN_AMBIGUOUS = "sign_ambiguous"

_MINUS = frozenset({"-", "−"})
_GROUP_SPACES = "   "
_INT = re.compile(rf"[0-9]+|[0-9]{{1,3}}(?:[{_GROUP_SPACES}][0-9]{{3}})+")
_DECIMAL = re.compile(rf"(?:[0-9]+|[0-9]{{1,3}}(?:[{_GROUP_SPACES}][0-9]{{3}})+)(?:[.,][0-9]+)?|[.,][0-9]+")
_DATES = (
    (re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})"), (0, 1, 2)),
    (re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})"), (2, 1, 0)),
    (re.compile(r"([0-9]{2})-([0-9]{2})-([0-9]{4})"), (2, 1, 0)),
)


@dataclass(frozen=True)
class Binding:
    arguments: dict[str, Any]  # parameter -> value, for the input model
    tokens: dict[str, str] = field(default_factory=dict)  # parameter -> token, or "context"


@dataclass(frozen=True)
class NeedsInput:
    parameter: str | None = None
    error: str | None = None  # "ValidationError" when the value was refused by the input model


@dataclass(frozen=True)
class ToolFailure:
    error: str  # exception class name, "WrongOutput" or "MissingContext"


def _unwrap(annotation: Any) -> Any:
    if get_origin(annotation) in (Union, UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation


def _ascii_digits(text: str) -> str:
    """Map every Unicode decimal digit to ASCII, for parsing only."""
    return "".join(str(d) if (d := unicodedata.decimal(ch, None)) is not None else ch for ch in text)


def _split_sign(text: str) -> tuple[int, str]:
    if text[:1] in _MINUS:
        return -1, text[1:]
    if text[:1] == "+":
        return 1, text[1:]
    return 1, text


def parse_as(fact: Fact, target_type: Any) -> Any:
    """The value of a fact read as `target_type`, or None when it does not parse (rule 13 for signs)."""
    target = _unwrap(target_type)
    text = fact.display
    if target is str:
        return text
    if target is date:
        ascii_text = _ascii_digits(text.strip())
        for pattern, (y, m, d) in _DATES:
            found = pattern.fullmatch(ascii_text)
            if found:
                try:
                    return date(int(found.group(y + 1)), int(found.group(m + 1)), int(found.group(d + 1)))
                except ValueError:
                    return None
        return None
    if target not in (int, Decimal) or fact.value == SIGN_AMBIGUOUS:
        return None
    sign, body = _split_sign(_ascii_digits(text.strip()))
    if target is int:
        if not _INT.fullmatch(body):
            return None
        return sign * int("".join(body.split()).replace(" ", "").replace(" ", ""))
    if not _DECIMAL.fullmatch(body):
        return None
    digits = re.sub(rf"[{_GROUP_SPACES}]", "", body).replace(",", ".")
    try:
        return Decimal(digits) * sign
    except InvalidOperation:
        return None


def candidates(param: FieldInfo, user_facts: list[Fact]) -> list[tuple[Fact, Any]]:
    """(fact, value) of the user facts that parse as the type of `param`, in text order, at most MAX_CANDIDATES."""
    target = param.annotation
    found: list[tuple[Fact, Any]] = []
    for fact in user_facts:
        if fact.source != "user":
            continue
        value = parse_as(fact, target)
        if value is not None:
            found.append((fact, value))
            if len(found) == MAX_CANDIDATES:
                break
    return found


def bind(
    tool: ToolSpec,
    user_facts: list[Fact],
    context: dict[str, Any],
    choose: Callable[[str, list[str]], str],
) -> Binding | NeedsInput | ToolFailure:
    """Fill every parameter of the tool by code; `choose` picks among tokens when several candidates fit."""
    arguments: dict[str, Any] = {}
    tokens: dict[str, str] = {}
    for name, info in tool.input_model.model_fields.items():
        if name in tool.context_params:
            if name not in context:
                return ToolFailure("MissingContext")
            arguments[name] = context[name]
            tokens[name] = "context"
            continue
        found = candidates(info, user_facts)
        picked: tuple[Fact, Any] | None = None
        if len(found) == 1:
            picked = found[0]
        elif len(found) > 1:
            options = [fact.token for fact, _ in found]
            choice = choose(name, [*options, NONE_OPTION])
            picked = next((pair for pair in found if pair[0].token == choice), None)
        if picked is None:
            if info.is_required():
                return NeedsInput(name)
            continue  # the input model fills the default
        arguments[name] = picked[1]
        tokens[name] = picked[0].token
    return Binding(arguments, tokens)


def invoke(tool: ToolSpec, arguments: dict[str, Any]) -> BaseModel | NeedsInput | ToolFailure:
    """Validate the arguments with the input model, call the tool, check its output type."""
    try:
        validated = tool.input_model(**arguments)
    except ValidationError:
        return NeedsInput(None, "ValidationError")
    try:
        result = tool.func(**{name: getattr(validated, name) for name in tool.input_model.model_fields})
    except Exception as exc:
        return ToolFailure(type(exc).__name__)
    if not isinstance(result, tool.output_model):
        return ToolFailure("WrongOutput")
    return result
