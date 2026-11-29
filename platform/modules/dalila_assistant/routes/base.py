"""dalila_assistant internal shared types: the stored state, the routed call and the route definition protocol."""
from typing import Protocol, get_args

from pydantic import BaseModel, ConfigDict, Field

from modules.dalila_assistant.models import (
    MAX_FOCUS_LOTS, Block, Citation, Focus, Outcome, RouteName, Script, StudyLink)
from modules.dalila_conversation.contract import (
    CHOICE_KEY_PATTERN, CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN, Channel, ConverseReply, Lang, Step)


MAX_OFFERED_CHOICES = 30


class OfferedChoice(BaseModel):
    """One button the last reply offered: its key and its label strings (system text, never visitor text)."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    key: str = Field(pattern=CHOICE_KEY_PATTERN)
    labels: tuple[str, ...] = Field(default=(), max_length=len(get_args(Lang)))


class AssistantState(BaseModel):
    """What is kept between turns: codes only, no text, no visitor word."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    guided_conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)
    guided_step: Step | None = None
    listed_lot_ids: tuple[int, ...] = Field(default=(), max_length=MAX_FOCUS_LOTS)
    focus_zone_code: int | None = None
    focus_lot_ids: tuple[int, ...] = Field(default=(), max_length=MAX_FOCUS_LOTS)
    cursor: int | None = None
    last_route: RouteName | None = None
    language: Lang = "fr"
    script: Script = "latin"
    offered_choices: tuple[OfferedChoice, ...] = Field(default=(), max_length=MAX_OFFERED_CHOICES)


class RouteCall(BaseModel):
    """The route picked by code and its parameters. `query` is the redacted text: held for the turn, never stored."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    route: RouteName
    zone_code: int | None = None
    lot_ids: tuple[int, ...] = Field(default=(), max_length=MAX_FOCUS_LOTS)
    query: str = ""
    features_text: str | None = None


class RouteContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    state: AssistantState
    language: Lang
    script: Script
    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    channel: Channel = "unknown"


class RouteResult(BaseModel):
    """What a route's one read-only tool produced. `code_text` is the full code-written answer."""
    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    output: BaseModel | None = None
    outcome: Outcome = "code_answer"
    blocks: list[Block] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    code_text: dict[Lang, str]
    focus: Focus = Field(default_factory=Focus)
    guided: ConverseReply | None = None
    study: StudyLink | None = None
    simulated: bool = False
    model_words: bool = False


class RouteDefinition(Protocol):
    name: RouteName
    description_fr: str   # digit-free: it goes to the route decision
    output_model: type[BaseModel] | None
    opaque_fields: frozenset[str]
    model_words: bool
    prompt_hint: dict[Lang, str]

    def run(self, call: RouteCall, ctx: RouteContext) -> RouteResult: ...
