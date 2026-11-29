"""agent: a LangGraph skeleton that answers a question from tools, with code-owned facts.

- facts come from code: every number, date and identifier is replaced by a token `⟦F<n>⟧` before a
  model sees it, and the model's draft is accepted only if it holds tokens and plain words
- the model never writes, alters, extends or joins a value: the draft is validated, then code puts
  the displays back and checks the result again
- every model call goes through `modules.inference.contract` by task name; no other model caller
- tools are read-only: the agent prepares, humans decide
- a step log carries no text and no value

Product agents declare an `AgentSpec` (routes, tools, task names, fixed texts) and call `run`.
"""
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from types import UnionType
from typing import Any, Callable, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from kernel.data_levels import DataLevel
from kernel.health import ModuleHealth
from modules.inference.contract import TASK_NAME_PATTERN

SCHEMA = None  # owns no tables

MAX_FACTS = 200
MAX_DRAFT_CHARS = 8000
MAX_VIEW_CHARS = 20000
MAX_QUESTION_CHARS = 4000
MAX_DECIDED_PARAMS = 8
MAX_CANDIDATES = 25
MAX_ROUTES = 26
MAX_UNIT_CHARS = 12

TOKEN_PATTERN = "⟦F([1-9][0-9]{0,2})⟧"
WHITESPACE_OK = frozenset({" ", "\u000a", " ", " "})
OPENERS = frozenset({"(", "«", "“", '"'})
CLOSERS = frozenset({")", "»", "”", '"'})
SENTENCE_PUNCT = frozenset({".", ",", ";", ":", "!", "?", "…", "،", "؛", "؟", "۔"})
BULLET = "•"
WORD_JOINERS = frozenset({"-", "‐", "'", "’"})
SIGN_CHARS = frozenset({"-", "−", "+"})  # hyphen-minus, minus sign, plus sign
UNIT_SYMBOLS = frozenset({"%", "‰", "°"})
UNIT_JOINERS = frozenset({".", "/"})
TEXT_KEYS = ("fallback_header", "needs_input", "unavailable", "tool_failed", "refused", "fact_label")
LANGUAGE_PATTERN = r"^[a-z]{2}$"

NONE_OPTION = "aucune"
FORBIDDEN_TOOL_WORDS = frozenset({
    "award", "approve", "sign", "notify", "pay", "attribuer", "approuver", "signer", "notifier", "payer",
})
TRACING_ENV_VARS = (
    "LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_HANDLER",
)

Outcome = Literal["answered", "out_of_scope", "needs_input", "refused", "unavailable", "tool_failed", "fallback"]

__all__ = [
    "DataLevel", "SCHEMA", "MAX_FACTS", "MAX_DRAFT_CHARS", "MAX_VIEW_CHARS", "MAX_QUESTION_CHARS",
    "MAX_DECIDED_PARAMS", "MAX_CANDIDATES", "MAX_ROUTES", "MAX_UNIT_CHARS", "TOKEN_PATTERN", "WHITESPACE_OK", "OPENERS",
    "CLOSERS", "SENTENCE_PUNCT", "BULLET", "WORD_JOINERS", "SIGN_CHARS", "UNIT_SYMBOLS", "UNIT_JOINERS",
    "TEXT_KEYS", "LANGUAGE_PATTERN", "NONE_OPTION", "FORBIDDEN_TOOL_WORDS", "TRACING_ENV_VARS", "Outcome",
    "alphabet_problems", "unit_ok", "Fact", "ToolSpec",
    "Route", "AgentSpec", "AgentRequest", "ToolCallRecord", "Step", "AgentReply", "AgentError", "run",
    "build_decide_request", "probe_decide_request", "health",
]

_LETTERS = frozenset({"Lu", "Ll", "Lt", "Lm", "Lo"})
_MARKS = frozenset({"Mn", "Mc", "Me"})
_INVISIBLE = frozenset({"Cf", "Cs", "Co", "Cn"})
_NAME_PATTERN = r"^[a-z][a-z_]*$"


class AgentError(RuntimeError):
    """Base of every error the agent raises on purpose."""


def _is_numeric(ch: str) -> bool:
    return unicodedata.numeric(ch, None) is not None


def _is_invisible(ch: str) -> bool:
    return unicodedata.category(ch) in _INVISIBLE


def alphabet_problems(text: str) -> list[str]:
    """Problem kinds (V2, V3, V5) of a text that holds no token, in order of first appearance; empty when it passes."""
    kinds: list[str] = []

    def add(kind: str) -> None:
        if kind not in kinds:
            kinds.append(kind)

    size = len(text)
    after_base = False  # the previous character is a letter, or an accepted combining mark after a letter
    line_start = True  # only spaces since the start of the line
    for i, ch in enumerate(text):
        category = unicodedata.category(ch)
        was_base, after_base = after_base, False
        if category in _INVISIBLE:
            add("invisible_char")
        elif ch in "⟦⟧":
            add("malformed_token")
        elif _is_numeric(ch):
            add("number_outside_token")
        elif category in _LETTERS:
            after_base = True
        elif category in _MARKS:
            if was_base:
                after_base = True
            else:
                add("char_not_allowed")
        elif ch in WHITESPACE_OK or ch in OPENERS or ch in CLOSERS or ch in SENTENCE_PUNCT:
            pass
        elif ch == BULLET:
            if not (line_start and text[i + 1:i + 2] == " "):
                add("char_not_allowed")
        elif ch in WORD_JOINERS:
            if not (was_base and i + 1 < size and unicodedata.category(text[i + 1]) in _LETTERS):
                add("char_not_allowed")
        else:
            add("char_not_allowed")
        if ch == "\n":
            line_start = True
        elif ch != " ":
            line_start = False
    return kinds


def unit_ok(unit: str) -> bool:
    """True when a unit holds 1 to MAX_UNIT_CHARS characters, each allowed by its place (rule 14)."""
    size = len(unit)
    if not 1 <= size <= MAX_UNIT_CHARS:
        return False
    after_base = False  # the previous character is a letter, or a combining mark after a letter
    for i, ch in enumerate(unit):
        category = unicodedata.category(ch)
        was_base, after_base = after_base, False
        if category in _INVISIBLE or _is_numeric(ch):
            return False
        if category in _LETTERS:
            after_base = True
        elif category in _MARKS:
            if not was_base:
                return False
            after_base = True
        elif ch in UNIT_SYMBOLS:
            pass
        elif ch in UNIT_JOINERS:
            if not (was_base and i + 1 < size and unicodedata.category(unit[i + 1]) in _LETTERS):
                return False
        elif ch == " ":
            if not (0 < i < size - 1 and unit[i - 1] != " " and unit[i + 1] != " "):
                return False
        else:
            return False
    return True


def _by_language(value: dict[str, str] | None, what: str, *, user_facing: bool = True) -> None:
    for language, text in (value or {}).items():
        if not re.fullmatch(LANGUAGE_PATTERN, language):
            raise ValueError(f"{what} language code must match {LANGUAGE_PATTERN}")
        if user_facing:
            _user_facing(text, what)


def _model_visible(text: str, what: str) -> str:
    if any(_is_numeric(ch) or _is_invisible(ch) for ch in text):
        raise ValueError(f"{what} must hold no numeric or invisible character")
    return text


def _user_facing(text: str, what: str) -> str:
    if alphabet_problems(text):
        raise ValueError(f"{what} must pass the draft alphabet")
    return text


class _AgentModel(BaseModel):
    """Base of every agent model: a validation error never prints its input."""
    model_config = ConfigDict(hide_input_in_errors=True)


class Fact(_AgentModel):
    token: str = Field(pattern=f"^{TOKEN_PATTERN}$")
    display: str = Field(repr=False)
    kind: Literal["number", "date", "identifier", "span"]
    source: Literal["user", "tool"]
    tool: str | None = None
    path: str | None = None
    value: Any = Field(default=None, repr=False)
    required: bool = False
    sign_ambiguous: bool = False


def _bindable(annotation: Any) -> bool:
    if annotation in (int, Decimal, date, str):
        return True
    if get_origin(annotation) in (Union, UnionType):
        args = [a for a in get_args(annotation) if a is not type(None)]
        return len(args) == 1 and args[0] in (int, Decimal, date, str)
    return False


def _nested_models(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    found: list[type[BaseModel]] = []
    for arg in get_args(annotation):
        found.extend(_nested_models(arg))
    return found


def _output_field_names(model: type[BaseModel], seen: frozenset = frozenset(), prefix: str = "") -> list[tuple[str, str]]:
    """(field name, dotted path) of every field of the output model, depth first."""
    names: list[tuple[str, str]] = []
    for name, info in model.model_fields.items():
        path = f"{prefix}{name}"
        names.append((name, path))
        for sub in _nested_models(info.annotation):
            if sub not in seen:
                names.extend(_output_field_names(sub, seen | {model}, f"{path}."))
    return names


def _strip_leaf(annotation: Any) -> Any:
    """The annotation without `Optional` and `list` wrappers."""
    while True:
        args = [a for a in get_args(annotation) if a is not type(None)]
        if get_origin(annotation) in (Union, UnionType) and len(args) == 1:
            annotation = args[0]
        elif get_origin(annotation) is list and len(args) == 1:
            annotation = args[0]
        else:
            return annotation


def _output_annotations(model: type[BaseModel], seen: frozenset = frozenset(), prefix: str = "") -> dict[str, Any]:
    """Dotted path -> annotation of every field of the output model, no list index."""
    found: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        path = f"{prefix}{name}"
        found[path] = info.annotation
        for sub in _nested_models(info.annotation):
            if sub not in seen:
                found.update(_output_annotations(sub, seen | {model}, f"{path}."))
    return found


class ToolSpec(_AgentModel):
    name: str = Field(pattern=_NAME_PATTERN)
    description: str = Field(min_length=1)
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    func: Callable
    level: DataLevel
    effect: Literal["read"] = "read"
    context_params: list[str] = Field(default_factory=list)
    required_fields: list[str] = Field(default_factory=list)
    opaque_fields: list[str] = Field(default_factory=list)
    units: dict[str, str] = Field(default_factory=dict)  # output path -> unit, attached by code
    view_names: dict[str, str] = Field(default_factory=dict)  # output field or path -> name shown to the model
    labels: dict[str, dict[str, str]] = Field(default_factory=dict)  # output path -> language -> label of the fallback line

    @field_validator("name")
    @classmethod
    def _no_decision_verb(cls, value: str) -> str:
        words = set(value.split("_"))
        if words & FORBIDDEN_TOOL_WORDS:
            raise ValueError("a tool never awards, approves, signs, notifies or pays")
        return value

    @field_validator("description")
    @classmethod
    def _description_visible(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("description must not be blank")
        return _model_visible(value, "description")

    @field_validator("labels")
    @classmethod
    def _labels_user_facing(cls, value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
        for by_language in value.values():
            _by_language(by_language, "label")
        return value

    @field_validator("units")
    @classmethod
    def _units_visible(cls, value: dict[str, str]) -> dict[str, str]:
        for unit in value.values():
            if not unit_ok(unit):
                raise ValueError("unit must pass the unit rule")
        return value

    @field_validator("view_names")
    @classmethod
    def _view_names_visible(cls, value: dict[str, str]) -> dict[str, str]:
        for shown in value.values():
            _model_visible(shown, "view name")
        return value

    @model_validator(mode="after")
    def _shape(self):
        inputs = self.input_model.model_fields
        for name in self.context_params:
            if name not in inputs:
                raise ValueError(f"context parameter {name!r} is not an input field")
        for name, info in inputs.items():
            _model_visible(name, "parameter name")
            if info.description:
                _model_visible(info.description, "parameter description")
            if name not in self.context_params and not _bindable(info.annotation):
                raise ValueError(f"parameter {name!r} has no bindable type (int, Decimal, date, str or Optional of one)")
        annotations = _output_annotations(self.output_model)
        keyed = {"unit": self.units, "label": self.labels, "view name": self.view_names}
        listed = {"required field": self.required_fields, "opaque field": self.opaque_fields}
        for what, paths in [*keyed.items(), *listed.items()]:
            for path in paths:
                if path not in annotations:
                    raise ValueError(f"{what} {path!r} is not a dotted output path")
        for what, paths in [("unit", self.units), ("label", self.labels), *listed.items()]:
            for path in paths:
                if _nested_models(annotations[path]):
                    raise ValueError(f"{what} {path!r} must name a leaf, not a model")
        for path in self.units:
            if _strip_leaf(annotations[path]) not in (int, float, Decimal):
                raise ValueError(f"unit {path!r} is allowed only on an int, float or Decimal leaf")
        for path in self.opaque_fields:
            if _strip_leaf(annotations[path]) is not str:
                raise ValueError(f"opaque field {path!r} must be a str leaf")
        for name, path in _output_field_names(self.output_model):
            if any(_is_numeric(ch) or _is_invisible(ch) for ch in name) and path not in self.view_names:
                raise ValueError(f"output field {path!r} must be digit-free or mapped in view_names")
        return self


class Route(_AgentModel):
    name: str = Field(pattern=_NAME_PATTERN)
    description: str
    tools: list[str] = Field(default_factory=list)
    reply: dict[str, str] | None = None  # language -> fixed reply of a route with no tool; `fr` required

    @field_validator("description")
    @classmethod
    def _description_visible(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("description must not be blank")
        return _model_visible(value, "route description")

    @field_validator("reply")
    @classmethod
    def _reply_user_facing(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is not None:
            _by_language(value, "fixed reply")
            if "fr" not in value:
                raise ValueError("a fixed reply must hold fr")
        return value

    @model_validator(mode="after")
    def _tools_or_reply(self):
        if bool(self.tools) == (self.reply is not None):
            raise ValueError("a route has either tools or a reply, never neither nor both")
        return self


def _canonical(text: str) -> str:
    return " ".join(text.split()).casefold()


class AgentSpec(_AgentModel):
    name: str = Field(pattern=_NAME_PATTERN)
    route_task: str = Field(pattern=TASK_NAME_PATTERN)
    bind_task: str = Field(pattern=TASK_NAME_PATTERN)
    draft_task: str = Field(pattern=TASK_NAME_PATTERN)
    routes: list[Route] = Field(min_length=1, max_length=MAX_ROUTES)
    tools: list[ToolSpec] = Field(default_factory=list)
    system_prompt: str = Field(min_length=1)
    max_redrafts: int = Field(default=1, ge=0, le=2)
    texts: dict[str, dict[str, str]] = Field(default_factory=dict)  # code-written replies: key, then language

    @field_validator("system_prompt")
    @classmethod
    def _prompt_visible(cls, value: str) -> str:
        return _model_visible(value, "system prompt")

    @field_validator("texts")
    @classmethod
    def _texts_user_facing(cls, value: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
        for key, by_language in value.items():
            if key not in TEXT_KEYS:
                raise ValueError(f"text key {key!r} is not one of TEXT_KEYS")
            _by_language(by_language, "fixed text")
        return value

    @model_validator(mode="after")
    def _consistent(self):
        route_names = [r.name for r in self.routes]
        if len(set(route_names)) != len(route_names):
            raise ValueError("route names must be unique")
        tool_names = [t.name for t in self.tools]
        if len(set(tool_names)) != len(tool_names):
            raise ValueError("tool names must be unique")
        descriptions = [_canonical(r.description) for r in self.routes]
        if len(set(descriptions)) != len(descriptions):
            raise ValueError("route descriptions must be distinct")
        by_name = {t.name: t for t in self.tools}
        for route in self.routes:
            for tool in route.tools:
                if tool not in by_name:
                    raise ValueError(f"route {route.name!r} names an unknown tool")
            decided = sum(
                len([p for p in by_name[tool].input_model.model_fields if p not in by_name[tool].context_params])
                for tool in route.tools
            )
            if decided > MAX_DECIDED_PARAMS:
                raise ValueError(f"route {route.name!r} binds more than {MAX_DECIDED_PARAMS} parameters")
        return self


class AgentRequest(_AgentModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS, repr=False)
    language: str = Field(default="fr", pattern=LANGUAGE_PATTERN)
    level: DataLevel | None = None  # None: inference treats it as confidential
    # code-filled tool parameters; None means "the code did not name this parameter"
    context: dict[str, int | Decimal | date | datetime | str | None] = Field(default_factory=dict, repr=False)


class ToolCallRecord(_AgentModel):
    tool: str
    arguments: dict[str, str] = Field(default_factory=dict)  # parameter -> token, or "context"
    ok: bool
    error: str | None = None


class Step(_AgentModel):
    """One line of the trace: no text and no value."""
    node: str
    outcome: str | None = None
    ms: float = Field(default=0, ge=0)
    task: str | None = None
    tool: str | None = None
    tokens: list[str] = Field(default_factory=list)  # token names
    problems: list[str] = Field(default_factory=list)  # problem kinds
    error: str | None = None  # exception class name
    count: int | None = None


class AgentReply(_AgentModel):
    text: str = Field(repr=False)
    outcome: Outcome
    route: str | None = None
    facts: list[Fact] = Field(default_factory=list)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    trace: list[Step] = Field(default_factory=list)
    # tool name -> the output model the tool returned, so a product reads the same object the graph saw
    outputs: dict[str, Any] = Field(default_factory=dict, repr=False, exclude=True)


def run(spec: AgentSpec, request: AgentRequest) -> AgentReply:
    """Answer one question; never raises for a failure of inference, guards, a tool or validation."""
    from modules.agent import service
    return service.run(spec, request)


def build_decide_request(spec: AgentSpec, masked_question: str, level: DataLevel | None = None):
    """The exact route `decide` request the graph sends for `spec` (the benchmark builds its requests with
    this, so it measures what production sends). The question must already be masked. Returns an inference
    `DecideRequest`."""
    from modules.agent import graph
    return graph.route_request(spec, masked_question, level)


def probe_decide_request(spec: AgentSpec):
    """`build_decide_request` on the module's fixed probe, `public`: its fingerprint ties a threshold to
    this spec's route prompt."""
    from modules.agent import graph
    return graph.probe_route_request(spec)


def health() -> ModuleHealth:
    """Module status: `ok` (the module holds no store)."""
    from modules.agent import service
    return service.health()
