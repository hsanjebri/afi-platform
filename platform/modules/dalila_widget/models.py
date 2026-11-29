"""dalila_widget models: the conversation port, site keys, the legacy format, exceptions and the internal ports."""
from typing import Annotated, Literal, Protocol, runtime_checkable

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator

MAX_QUESTION_CHARS = 1000

Language = Literal["fr", "ar", "en"]
_LANGUAGES = ("fr", "ar", "en")

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_CHARS)]
PositiveId = Annotated[int, Field(strict=True, gt=0)]
CONVERSATION_ID_PATTERN = r"^[0-9a-f]{32}$"  # the id the conversation agent returns; kept by the script in memory
ConversationId = Annotated[str, StringConstraints(pattern=CONVERSATION_ID_PATTERN)]
CitationLabel = Literal["legal", "contractual", "internal", "recommendation"]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PageContext(_Frozen):
    zone_code: PositiveId | None = None
    zone_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] | None = None
    lot_id: PositiveId | None = None
    language: Language = "fr"


class ConversationRequest(_Frozen):
    question: Question
    context: PageContext
    channel: Literal["widget", "legacy"]
    conversation_id: ConversationId | None = None


class WidgetRequest(_Frozen):
    """Body of POST /dalila/widget/ask (unknown fields refused; an old script sends no conversation id)."""
    question: Question
    context: PageContext = PageContext()
    conversation_id: ConversationId | None = None


class RowSource(_Frozen):
    kind: Literal["row"] = "row"
    table: str
    column: str
    row: str
    data_version: str | None = None


class AggregateSource(_Frozen):
    kind: Literal["aggregate"] = "aggregate"
    table: str
    filter: str
    count: int = Field(ge=0)
    data_version: str | None = None


AnswerSource = Annotated[RowSource | AggregateSource, Field(discriminator="kind")]


class FollowUp(_Frozen):
    label: str
    question: str


class WidgetCitation(_Frozen):
    """A source shown under an answer; the excerpt is verbatim and is rendered as text, never as HTML."""
    title: str
    url: str | None = None
    excerpt: str
    label: CitationLabel


class ConversationAnswer(_Frozen):
    text: str
    language: Language
    sources: list[AnswerSource] = Field(default_factory=list)
    follow_ups: list[FollowUp] = Field(default_factory=list)
    provisional: bool
    answerer: str
    conversation_id: ConversationId | None = None
    citations: list[WidgetCitation] = Field(default_factory=list)


class SpokenConversationRequest(_Frozen):
    """A spoken widget turn: the transcript the voice module heard, after the route checked consent."""
    transcript: Question
    context: PageContext = PageContext()
    conversation_id: ConversationId | None = None
    consent_version: str = Field(min_length=1)


class SpokenConversationAnswer(_Frozen):
    answer: ConversationAnswer
    audio_b64: str | None = None
    audio_mime: str | None = None


class SiteKey(_Frozen):
    """A site key as shown to admins: never the key and never its hash."""
    key_id: str
    site: str
    allowed_origins: list[str]
    rate_limit_per_minute: int
    legacy_origin_only: bool = False
    legacy_origin_rate_limit_per_minute: int | None = None
    issued_at: AwareDatetime
    issued_by: str
    revoked_at: AwareDatetime | None = None
    revoked_by: str | None = None


class StoredKey(SiteKey):
    """Internal: a SiteKey plus the sha256 (hex) of the full key. Not re-exported by the contract."""
    secret_sha256: str


class IssuedKey(_Frozen):
    """Returned once by issue_site_key: the full key is never available again."""
    key: str
    record: SiteKey


class SiteAccess(_Frozen):
    key_id: str
    site: str
    origin: str | None = None


class LegacyChatRequest(BaseModel):
    """Assumed old chatbot request (to_confirm). Unknown fields are ignored; a `lang` outside fr, ar, en is fr."""
    model_config = ConfigDict(frozen=True, extra="ignore")

    question: Question
    lang: Language = "fr"
    session_id: str | None = None

    @field_validator("lang", mode="before")
    @classmethod
    def _lang_falls_back_to_french(cls, value):
        return value if value in _LANGUAGES else "fr"


class LegacyChatResponse(_Frozen):
    success: Literal[True] = True
    answer: str
    lang: Language
    session_id: str | None = None


class LegacyChatRefusal(_Frozen):
    success: Literal[False] = False
    answer: str = ""
    error: str


class AccessRefused(Exception):
    def __init__(
        self,
        reason: Literal["missing_key", "unknown_key", "revoked_key", "origin_not_allowed", "rate_limited",
                        "limiter_unavailable", "store_unavailable"],
        retry_after: int | None = None,
    ):
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after


class KeyRefused(Exception):
    def __init__(
        self,
        reason: Literal["site_invalid", "no_origin", "too_many_origins", "invalid_origin", "origin_taken",
                        "rate_limit_out_of_range", "unknown_key", "already_revoked", "audit_unavailable"],
    ):
        super().__init__(reason)
        self.reason = reason


class RateDecision(_Frozen):
    allowed: bool
    retry_after: int = 0


class ConversationPort(Protocol):
    def answer(self, request: ConversationRequest) -> ConversationAnswer: ...


@runtime_checkable
class SpokenConversationPort(Protocol):
    """A conversation port that also answers a spoken turn (with the reply audio when it can be synthesized)."""
    def answer_spoken(self, request: SpokenConversationRequest) -> SpokenConversationAnswer: ...


class KeyStore(Protocol):
    def insert(self, record: StoredKey) -> None:
        """Raises KeyRefused("origin_taken") when an origin is bound to another active key."""

    def get(self, key_id: str) -> StoredKey | None: ...

    def revoke(self, key_id: str, at: AwareDatetime, by: str) -> StoredKey:
        """Raises KeyRefused("unknown_key") or KeyRefused("already_revoked")."""

    def list(self) -> list[StoredKey]:
        """Ordered by issued_at."""

    def find_active_by_origin(self, origin: str) -> StoredKey | None: ...

    def set_legacy_origin_only(self, key_id: str, enabled: bool, limit: int | None) -> StoredKey:
        """Raises KeyRefused("unknown_key") or KeyRefused("already_revoked")."""


class RateLimiter(Protocol):
    def hit(self, bucket: str, limit: int) -> RateDecision:
        """Count one request in `bucket` (`<key_id>` or `<key_id>:origin-only`) for the current 60 s window."""
