"""dalila_assistant models: the request, the reply, its blocks and citations, and the spoken pair."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.dalila_conversation.contract import (
    CHOICE_KEY_PATTERN, CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN, Channel, ChoiceOption, ConverseReply, Lang)

MAX_TEXT_CHARS = 500   # equals the dalila_conversation cap: find-land text is passed through unchanged
MAX_EXCERPT_CHARS = 400
MAX_FOCUS_LOTS = 3
MAX_TABLE_ROWS = 20

RouteName = Literal["find_land", "guided_choice", "zone_facts", "lot_facts", "compare_lots", "next_lot", "activity",
                    "equipment", "knowledge", "incentives", "study", "off_topic", "unclear"]
Outcome = Literal["answered", "code_answer", "guided", "needs_input", "no_written_source", "off_topic", "unavailable"]
CitationLabel = Literal["legal", "contractual", "internal", "recommendation"]
CitationKind = Literal["source_page", "zone_document", "catalogue"]
Script = Literal["latin", "arabic"]
StudyLang = Literal["fr", "ar", "en"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class ParagraphBlock(_Frozen):
    type: Literal["paragraph"] = "paragraph"
    text: str


class ItemBlock(_Frozen):
    type: Literal["item"] = "item"
    text: str


class TableBlock(_Frozen):
    type: Literal["table"] = "table"
    columns: list[str] = Field(min_length=1)
    rows: list[list[str]] = Field(default_factory=list, max_length=MAX_TABLE_ROWS)

    @model_validator(mode="after")
    def _rows_fit_columns(self):
        if any(len(row) > len(self.columns) for row in self.rows):
            raise ValueError("a table row is longer than its columns")
        return self


Block = Annotated[ParagraphBlock | ItemBlock | TableBlock, Field(discriminator="type")]


class Citation(_Frozen):
    """A source shown under an answer; `excerpt` is verbatim from the tool."""
    kind: CitationKind
    title: str
    url: str | None = None
    document: str | None = None
    page: int | None = Field(default=None, ge=0)
    article: str | None = None
    version: str | None = None
    excerpt: str = Field(max_length=MAX_EXCERPT_CHARS)
    fetched_at: str | None = None
    label: CitationLabel


class Focus(_Frozen):
    zone_code: int | None = None
    lot_ids: list[int] = Field(default_factory=list, max_length=MAX_FOCUS_LOTS)


class StudyLink(_Frozen):
    lot_id: int
    lang: StudyLang


class AssistantRequest(_Frozen):
    """One turn: typed text (1..500 characters after trim) or a guided button key, never both, never neither."""
    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)
    text: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT_CHARS)
    choice: str | None = Field(default=None, pattern=CHOICE_KEY_PATTERN)
    language: Lang | None = None
    channel: Channel = "unknown"

    @model_validator(mode="before")
    @classmethod
    def _trim_text(cls, data):
        if isinstance(data, dict) and isinstance(data.get("text"), str):
            data = {**data, "text": data["text"].strip()}
        return data

    @model_validator(mode="after")
    def _one_of_text_or_choice(self):
        if (self.text is None) == (self.choice is None):
            raise ValueError("a turn holds either text or a choice")
        return self


class AssistantReply(_Frozen):
    conversation_id: str = Field(pattern=CONVERSATION_ID_PATTERN)
    route: RouteName
    outcome: Outcome
    text: str
    language: Lang
    script: Script
    model_written: bool
    grounding_problems: list[str] = Field(default_factory=list)
    blocks: list[Block] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    guided: ConverseReply | None = None
    choices: list[ChoiceOption] = Field(default_factory=list)
    focus: Focus = Field(default_factory=Focus)
    study: StudyLink | None = None
    simulated: bool = False


class SpokenAskRequest(_Frozen):
    """A spoken turn: the transcript the voice module heard (1..500 characters)."""
    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)
    transcript: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    language: Lang | None = None
    channel: Channel = "unknown"


class SpokenAssistantReply(_Frozen):
    reply: AssistantReply
    audio_b64: str | None = None
    audio_mime: str | None = None
    spoken: bool = False
