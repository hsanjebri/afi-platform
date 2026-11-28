"""dalila_sources contract: the only file other modules may import."""
import unicodedata
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from urllib.parse import urlsplit

from kernel.health import ModuleHealth

SCHEMA = "dalila_sources"  # PostgreSQL schema owned by this module
COLLECTION = "dalila_sources"  # retrieval collection holding the indexed source text

SourceKind = Literal["html", "pdf"]
SourceLevel = Literal["public", "internal"]
Outcome = Literal["fetched", "unchanged", "flagged", "no_text", "failed", "retired"]
ReasonClass = Literal[
    "invalid_url", "scheme_refused", "port_refused", "non_canonical_ip", "address_refused", "dns_failed",
    "connect_failed", "tls_failed", "timeout", "deadline", "too_large", "too_many_redirects", "redirect_refused",
    "http_status", "content_type", "encoding", "extract_failed", "extract_timeout", "internal",
]
RetrievalState = Literal["absent", "present", "withdrawal_pending"]  # present: retrieval may hold text for the source
RetrievalAction = Literal[
    "none", "indexed", "withdrawn", "index_failed", "withdrawal_failed", "redaction_failed", "redaction_unsafe",
]
RunError = Literal["config_invalid", "run_in_progress", "store_failed"]
DocumentState = Literal["ready", "flagged", "rejected"]
RunStatus = Literal["completed", "failed", "skipped"]
Trigger = Literal["schedule", "manual"]
Decision = Literal["confirmed", "rejected"]
IndexOutcome = Literal[
    "indexed", "deferred", "superseded", "inactive", "redaction_failed", "redaction_unsafe", "index_failed",
    "not_applicable",
]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SourceSpec(_Model):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    url: str = Field(max_length=2000)
    kind: SourceKind
    title: str = Field(min_length=1, max_length=200)
    level: SourceLevel = "public"

    @model_validator(mode="after")
    def _check_url(self) -> "SourceSpec":
        try:
            parts = urlsplit(self.url)
            host = parts.hostname
        except ValueError:
            raise ValueError("url is not valid") from None
        if parts.scheme not in {"http", "https"} or not host:
            raise ValueError("url must be http or https with a host")
        return self


class GateFinding(_Model):
    code: str
    part: Literal["visible", "source"]
    count: int


class SourceStatus(_Model):
    id: str
    url: str
    kind: SourceKind
    title: str
    level: SourceLevel
    active: bool
    current_document_id: str | None
    retrieval_state: RetrievalState
    indexed_document_id: str | None
    indexed_at: AwareDatetime | None
    last_outcome: Outcome | None
    last_reason: ReasonClass | None
    last_retrieval: RetrievalAction | None
    last_http_status: int | None
    last_run_at: AwareDatetime | None
    last_success_at: AwareDatetime | None
    consecutive_failures: int


class DecisionRecord(_Model):
    review_round: int
    decision: Decision
    findings: list[str]
    decided_by: str
    decided_at: AwareDatetime
    audit_event_id: str


class DocumentSummary(_Model):
    id: str
    source_id: str
    fetched_url: str
    title: str
    body_sha256: str
    content_sha256: str
    char_count: int
    fetched_at: AwareDatetime
    final_url: str
    state: DocumentState
    current: bool
    in_retrieval: bool
    gate_version: str
    findings: list[GateFinding]
    review_round: int
    open_findings: list[str]
    last_decision: DecisionRecord | None


class DocumentDetail(DocumentSummary):
    text: str
    source_text: str | None
    decisions: list[DecisionRecord]


class RunItem(_Model):
    source_id: str
    outcome: Outcome | None
    reason: ReasonClass | None
    retrieval: RetrievalAction
    http_status: int | None
    bytes_read: int
    document_id: str | None
    duration_ms: int
    error_type: str | None


class RunReport(_Model):
    id: str
    trigger: Trigger
    status: RunStatus
    error: RunError | None
    started_at: AwareDatetime
    finished_at: AwareDatetime | None
    counts: dict[str, int]
    items: list[RunItem]


class DecisionResult(_Model):
    document: DocumentSummary
    indexed: bool
    index_outcome: IndexOutcome


class SourcesError(Exception):
    """Base error of the module. Messages carry codes and ids only, never fetched content."""


class SourceConfigInvalid(SourcesError):
    def __init__(self, problem: str, position: int | None = None) -> None:
        super().__init__(problem if position is None else f"{problem} (entry {position})")
        self.problem = problem
        self.position = position


class DocumentNotFound(SourcesError):
    def __init__(self, document_id: str) -> None:
        super().__init__(f"document not found: {document_id}")
        self.document_id = document_id


class DecisionConflict(SourcesError):
    def __init__(self, reason: Literal["already_decided", "superseded", "inactive", "not_flagged"]) -> None:
        super().__init__(reason)
        self.reason = reason


class DecisionNotRecorded(SourcesError):
    """The audit entry could not be written, so the decision was not stored."""


def run_sources(trigger: Trigger = "manual") -> RunReport:
    if trigger not in ("schedule", "manual"):
        raise ValueError("trigger must be 'schedule' or 'manual'")
    from modules.dalila_sources import service
    return service.run_sources(trigger)


def list_sources() -> list[SourceStatus]:
    from modules.dalila_sources import service
    return service.list_sources()


def list_runs(limit: int = 20) -> list[RunReport]:
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    from modules.dalila_sources import service
    return service.list_runs(limit)


def list_documents(state: DocumentState | None = "flagged", limit: int = 50) -> list[DocumentSummary]:
    if state is not None and state not in ("ready", "flagged", "rejected"):
        raise ValueError("state must be 'ready', 'flagged', 'rejected' or None")
    if not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    from modules.dalila_sources import service
    return service.list_documents(state, limit)


def get_document(document_id: str) -> DocumentDetail:
    from modules.dalila_sources import service
    return service.get_document(document_id)


REVIEWER_MAX_CHARS = 100


def check_reviewer(decided_by: object) -> None:
    """Refuse a blank, overlong or control-character reviewer before anything is written."""
    if not isinstance(decided_by, str) or not decided_by.strip():
        raise ValueError("decided_by is required")
    if len(decided_by) > REVIEWER_MAX_CHARS:
        raise ValueError("decided_by is too long")
    if any(unicodedata.category(ch) in ("Cc", "Cf") for ch in decided_by):
        raise ValueError("decided_by has control characters")


def decide_document(document_id: str, decision: Decision, decided_by: str) -> DecisionResult:
    if decision not in ("confirmed", "rejected"):
        raise ValueError("decision must be 'confirmed' or 'rejected'")
    check_reviewer(decided_by)
    from modules.dalila_sources import review
    return review.decide_document(document_id, decision, decided_by)


def health() -> ModuleHealth:
    from modules.dalila_sources import service
    return service.health()
