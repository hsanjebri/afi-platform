"""dalila_conversation public contract: the guided request flow of Dalila and its typed reply.

The state holds codes only (governorate, zone, area, chosen lots, language, script): no free text, no visitor word.
Every lot value of the reply is copied by code from `dalila_tools.rank_lots`; the model writes one short
introduction and may cite the candidate count only. Implementations are imported lazily.
"""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kernel.health import ModuleHealth


SCHEMA = None  # owns no tables: the dialogue state lives in a store, no table

Step = Literal["governorate", "zone", "area", "ranked", "done"]
TagKind = Literal["ZONE", "LOT", "CHOIX", "PDF"]
Outcome = Literal["question", "ranked", "fewer_than_three", "none_found", "restate", "fallback", "forgotten"]

DEVICE_ID_PATTERN = r"^[A-Za-z0-9_-]{16,64}$"
CONVERSATION_ID_PATTERN = r"^[0-9a-f]{32}$"
CHOICE_KEY_PATTERN = r"^[a-z_]{1,32}:[0-9a-z_]{1,32}$"
MAX_TEXT_CHARS = 500
MAX_CHOSEN_LOTS = 3
MAX_REQUESTED_AREA = 10_000_000   # team choice, `recommendation`: no source states an upper bound
RANKED_TOP = 3                    # equals `dalila_tools` tools.yaml `ranking.default_top` (asserted by a test)
RESTART_KEY = "flow:restart"
LANGUAGES: tuple[str, ...] = ("fr", "ar")
SCRIPTS: tuple[str, ...] = ("latin", "arabic")


class DialogueState(BaseModel):
    """What a device remembers: codes and references only, no text and no visitor word."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    step: Step = "governorate"
    governorate_id: int | None = Field(default=None, ge=1)
    zone_code: int | None = Field(default=None, ge=1)
    requested_area: int | None = Field(default=None, ge=1, le=MAX_REQUESTED_AREA)
    shown_lot_ids: tuple[int, ...] = Field(default=(), max_length=RANKED_TOP)
    chosen_lot_ids: tuple[int, ...] = Field(default=(), max_length=MAX_CHOSEN_LOTS)
    language: Literal["fr", "ar"] = "fr"
    script: Literal["latin", "arabic"] = "latin"


class ChoiceOption(BaseModel):
    """A button: its key is what comes back, its label is written by code in both languages."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    key: str = Field(pattern=CHOICE_KEY_PATTERN)
    labels: dict[str, str]           # "fr" and "ar", both required
    value: int | None                # the code written into the state; None means "any"

    @model_validator(mode="after")
    def _both_languages(self):
        if set(self.labels) != set(LANGUAGES):
            raise ValueError("a label is written in fr and ar")
        if not all(self.labels[language].strip() for language in LANGUAGES):
            raise ValueError("a label is never blank")
        return self


class Tag(BaseModel):
    """An opaque marker of the screen; its reference is code-owned."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    kind: TagKind
    ref: int | str


class RankedLotView(BaseModel):
    """One ranked lot, copied field by field from `dalila_tools.RankedLot`; never recomputed."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    rank: int = Field(ge=1)
    lot_id: int = Field(ge=1)
    zone_code: int | None
    zone_name_fr: str | None
    zone_name_ar: str | None
    area: int | None
    score: Decimal
    max_score: Decimal


class ConverseRequest(BaseModel):
    """One turn: either typed text or the key of a button, never both and never neither."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)
    text: str | None = Field(default=None, min_length=1, max_length=MAX_TEXT_CHARS)
    choice: str | None = Field(default=None, pattern=CHOICE_KEY_PATTERN)
    language: Literal["fr", "ar"] | None = None   # the screen locale; None keeps the stored/detected one

    @model_validator(mode="after")
    def _one_of_text_or_choice(self):
        if (self.text is None) == (self.choice is None):
            raise ValueError("a turn holds either text or a choice")
        return self


class ResumeRequest(BaseModel):
    """Opening a kept conversation: the screen's ids and locale, no text and no button."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    conversation_id: str = Field(pattern=CONVERSATION_ID_PATTERN)
    language: Literal["fr", "ar"] | None = None   # the screen locale; None keeps the stored one


class ConverseReply(BaseModel):
    """What the screen shows: a code-written text, code-built cards, buttons and tags. No price, no date."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    conversation_id: str = Field(pattern=CONVERSATION_ID_PATTERN)
    step: Step
    text: str
    tags: list[Tag] = Field(default_factory=list)
    choices: list[ChoiceOption] = Field(default_factory=list)
    ranked: list[RankedLotView] = Field(default_factory=list)
    candidates: int | None = Field(default=None, ge=0)
    outcome: Outcome
    model_written: bool
    grounding_problems: list[str] = Field(default_factory=list)
    simulated: bool = False


class SpokenRequest(BaseModel):
    """A spoken turn (#34): the words the voice module heard, already shown to the visitor."""
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    conversation_id: str | None = Field(default=None, pattern=CONVERSATION_ID_PATTERN)
    transcript: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    language: Literal["fr", "ar"] | None = None


class SpokenReply(BaseModel):
    """The turn's reply, the button the words matched (None: they went in as typed text) and the spoken reply."""

    reply: ConverseReply
    matched_choice: str | None = None
    audio_b64: str | None = None   # the spoken reply (WAV), base64; None when it could not be spoken
    audio_mime: str | None = None
    spoken: bool = False


def converse(request: ConverseRequest, *, evidence: bool = True) -> ConverseReply:
    """Run one turn of the guided flow; never raises for a model, tool or store failure.

    A typed word the flow did not understand, followed by a zone button, is kept as evidence for the learning
    loop (dalila_learning) after anonymisation; `evidence=False` (spoken turns) keeps nothing.
    """
    from modules.dalila_conversation import service
    return service.converse(request, evidence=evidence)


def resume(request: ResumeRequest) -> ConverseReply:
    """The reply of the current step of a kept conversation; never calls the model.

    An unknown or expired id gives a fresh conversation with a new id (as `memory.begin`), so a stale browser can
    never resume someone else's state.
    """
    from modules.dalila_conversation import service
    return service.resume(request)


def converse_spoken(request: SpokenRequest) -> SpokenReply:
    """A spoken turn: the transcript matched to an offered button (else typed text), the normal turn, then the
    reply spoken in Dalila's voice at level `public`. A failed synthesis leaves a text reply; never raises for it."""
    from modules.dalila_conversation import spoken
    return spoken.converse_spoken(request, converse=converse, resume=resume)


def forget(device_id: str, conversation_id: str) -> None:
    """Erase the dialogue state of this device and conversation; unknown keys are ignored."""
    from modules.dalila_conversation import memory
    memory.forget(device_id, conversation_id)


def health() -> ModuleHealth:
    """Module status: `ok` (the state lives in a store, no schema of its own)."""
    return ModuleHealth(module="dalila_conversation", status="ok", db_schema=SCHEMA,
                        details={"functions": ["converse", "resume", "forget", "converse_spoken"]})
