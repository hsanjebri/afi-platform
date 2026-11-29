"""proc_conversation public contract: the closed state of references both assistants remember, and its functions.

The state holds references only (tender, lot, route, duration in days, article key, nature, reply language): no
text, amount, estimate, name or date is representable. Implementations are imported lazily.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kernel.health import ModuleHealth
from modules.proc_legal.contract import ARTICLE_KEY_PATTERN

SCHEMA = "proc_conversation"  # reserved: the state lives in Redis, no table

Assistant = Literal["briefing", "legal"]
BriefingTopicRef = Literal["at_risk", "tender", "save_tender", "save_all", "schedule", "what_if", "alerts",
                           "portfolio", "execution_status"]
LegalSectionRef = Literal["tender", "article", "procedure", "search"]
NatureRef = Literal["works", "supplies", "services", "studies"]
CategoryRef = Literal["works", "it_telecom_studies_and_supplies", "other_supplies_and_services", "other_studies"]
LanguageRef = Literal["fr", "ar", "aeb", "en"]
FormatRef = Literal["short", "detailed", "table", "standard"]

CONVERSATION_ID_PATTERN = r"^[A-Za-z0-9_-]{22}$"
OWNER_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class ConversationState(BaseModel):
    """What a conversation remembers: references only, every field optional."""
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    tender: int | None = Field(default=None, ge=1, le=9999)
    lot: int | None = Field(default=None, ge=1, le=99)
    topic: BriefingTopicRef | None = None
    sections: tuple[LegalSectionRef, ...] = Field(default=(), max_length=4)
    evaluation_max_days: int | None = Field(default=None, ge=0, le=3650)
    article: str | None = Field(default=None, pattern=ARTICLE_KEY_PATTERN, max_length=32)
    nature: NatureRef | None = None
    category: CategoryRef | None = None
    language: LanguageRef | None = None
    format: FormatRef | None = None  # last explicitly-requested format (#156)

    @model_validator(mode="after")
    def _dependent_references(self) -> "ConversationState":
        if self.lot is not None and self.tender is None:
            raise ValueError("lot requires tender")
        if self.category is not None and self.nature is None:
            raise ValueError("category requires nature")
        return self


class Named(BaseModel):
    """What the question or the screen names this turn: loose, so partial or out-of-bounds values can enter."""
    tenders: tuple[int, ...] = ()
    lot: int | None = None
    article: str | None = None
    article_count: int = 0
    nature: NatureRef | None = None
    category: CategoryRef | None = None
    days: tuple[int, ...] = ()
    language: LanguageRef | None = None
    format: FormatRef | None = None  # explicit format sent by the screen (#156)


class Cues(BaseModel):
    """What code read in a question. No value of an amount or bare number run is ever carried."""
    tender_anaphora: bool = False
    article_anaphora: bool = False
    correction: bool = False
    continuation: bool = False
    tenders: tuple[int, ...] = ()
    lot: int | None = None
    lot_only: bool = False
    days: tuple[int, ...] = ()
    articles: tuple[str, ...] = ()
    has_percent: bool = False   # a percentage (#159): its own class, never an amount nor a bare number
    has_amount: bool = False
    has_bare: bool = False
    reference_amount: bool = False  # an amount run sits right after a tender or lot keyword; its value is not carried
    language: LanguageRef | None = None
    format: FormatRef | None = None  # detected format preference: short | detailed | table (#156)


class Resolution(BaseModel):
    """The merge of the stored state, the cues and the named references."""
    references: ConversationState | None = None
    inherited: frozenset[str] = frozenset()
    reuse_route: bool = False
    missing_tender: bool = False
    unclear_number: bool = False
    valid: bool = True


class Turn(BaseModel):
    """The conversation of one turn: its id (fresh unless the given one was found), its state, and whether it continues."""
    conversation_id: str = Field(pattern=CONVERSATION_ID_PATTERN)
    state: ConversationState
    continued: bool


class ResetRequest(BaseModel):
    assistant: Assistant
    conversation_id: str = Field(pattern=CONVERSATION_ID_PATTERN)


def read_cues(question: str) -> Cues:
    from modules.proc_conversation import cues
    return cues.read_cues(question)


def mentions(question: str, value: int) -> bool:
    """True when some number run of the question, whatever its class, equals `value`."""
    from modules.proc_conversation import cues
    return cues.mentions(question, value)


def is_amount(question: str, value: int) -> bool:
    """True when a run of that value in the question is classified as an amount."""
    from modules.proc_conversation import cues
    return cues.is_amount(question, value)


def resolve(state: ConversationState, cues: Cues, named: Named) -> Resolution:
    from modules.proc_conversation import resolution
    return resolution.resolve(state, cues, named)


def begin(assistant: Assistant, owner_id: str, conversation_id: str | None) -> Turn:
    """Continue the given conversation when its state is found for this owner and assistant, else start a fresh one."""
    from modules.proc_conversation import service
    return service.begin(assistant, owner_id, conversation_id)


def save(assistant: Assistant, owner_id: str, conversation_id: str, state: ConversationState) -> None:
    """Store the state and restart the idle expiry; a store failure is swallowed."""
    from modules.proc_conversation import service
    service.save(assistant, owner_id, conversation_id, state)


def forget(assistant: Assistant, owner_id: str, conversation_id: str) -> None:
    from modules.proc_conversation import service
    service.forget(assistant, owner_id, conversation_id)


def health() -> ModuleHealth:
    from modules.proc_conversation import service
    return service.health(SCHEMA)
