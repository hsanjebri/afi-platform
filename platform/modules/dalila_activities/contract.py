"""dalila_activities: allowed and forbidden activities of an industrial zone, from its specification documents.

A zone's table is a fact table: every row cites a document, a page and a clause quoted verbatim. Rows are proposed by
code, carry the label « à valider » until a person confirms the zone's table (an audited, human decision), and the two
checks answer only from a confirmed, current table. Every rule they state is labelled `contractual`. No model call is
made here. Documents are data, never instructions: nothing read from a document is put in a log line or an error message.

Reason codes (str):
- activity and neighbour answers `reason`: `zone_not_confirmed`, `confirmation_stale`, `activity_not_in_vocabulary`,
  `ambiguous_activity`, `no_clause`, `conflicting_rows`, `lot_not_found`,
  `lot_not_in_zone`; `stale_because`: `document_changed`, `vocabulary_changed`; neighbour `reasons` hold the `why` codes of the findings.
- `ReviewRefused.reason`: `row_decided`, `row_changed`, `unknown_activity`, `document_not_in_zone`,
  `document_not_current`, `page_out_of_range`, `page_unread`, `quote_not_on_page`, `no_document_read`,
  `table_changed`, `superseded_rows:<n>`, `unknown_activity:<ids>`, `conflicting_rows:<ids>`,
  `incomplete:<unread_pages>:<unread_documents>`, `superseded`, `already_confirmed`, `not_pending`.
- `ExtractionRefused.reason`: `documents_dir_unset`, `no_specification_types`.
"""
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from kernel.data_levels import DataLevel
from kernel.health import ModuleHealth

SCHEMA = "dalila_activities"  # PostgreSQL schema owned by this module

DRAFT_LABEL = "à valider"
DRAFT_LABEL_AR = "في انتظار المصادقة"
RULE_KIND = "contractual"  # a zone specification is a contractual document for the investor who signs it

STATUS_LABELS: Mapping[str, Mapping[str, str]] = MappingProxyType({
    "allowed": MappingProxyType({"fr": "autorisée", "ar": "مسموح بها"}),
    "forbidden": MappingProxyType({"fr": "interdite", "ar": "ممنوعة"}),
    "conditional": MappingProxyType({"fr": "sous condition", "ar": "مشروطة"}),
    "unknown": MappingProxyType({"fr": "inconnue", "ar": "غير معروفة"}),
    "not_confirmed": MappingProxyType({"fr": "non confirmée", "ar": "غير مؤكدة"}),
})

NEIGHBOUR_LABELS: Mapping[str, Mapping[str, str]] = MappingProxyType({
    "compatible": MappingProxyType({"fr": "compatible", "ar": "متوافق"}),
    "incompatible": MappingProxyType({"fr": "incompatible", "ar": "غير متوافق"}),
    "undetermined": MappingProxyType({"fr": "indéterminé", "ar": "غير محدد"}),
    "no_rule": MappingProxyType({"fr": "aucune règle", "ar": "لا توجد قاعدة"}),
})

TABLE_LEVELS: Mapping[str, DataLevel] = MappingProxyType({
    "documents": "public",
    "pages": "public",
    "activity_rows": "public",
    "confirmed_rows": "public",
    "confirmations": "internal",
    "zone_locks": "internal",
})

QUOTE_MIN, QUOTE_MAX = 10, 1000
ACTIVITY_QUERY_MAX = 200

ACTION_ROW_ADDED = "dalila_activities.row.added"
ACTION_ROW_EDITED = "dalila_activities.row.edited"
ACTION_ROW_REJECTED = "dalila_activities.row.rejected"
ACTION_ZONE_CONFIRMED = "dalila_activities.zone_table.confirmed"  # last segment `confirmed`: audit requires a validation
ACTION_CONFIRMATION_ABANDONED = "dalila_activities.confirmation.abandoned"

ActivityStatus = Literal["allowed", "forbidden", "conditional"]
RowKind = Literal["activity", "adjacency"]
RowState = Literal["pending", "confirmed", "rejected"]
ProposedBy = Literal["pattern", "person"]
PageSource = Literal["text_layer", "ocr", "unread"]
ConfirmationState = Literal["pending_audit", "active", "superseded", "abandoned", "already_confirmed", "audit_failed"]
ActivationResult = Literal["activated", "abandoned", "already_confirmed", "not_pending"]
ActivityAnswerKind = Literal["allowed", "forbidden", "conditional", "unknown", "not_confirmed"]
NeighbourAnswerKind = Literal["compatible", "incompatible", "undetermined", "no_rule", "not_confirmed"]
FindingOutcome = Literal["breach", "clear", "not_evaluable"]
FindingWhy = Literal["conditional_rule", "no_partner", "neighbours_unavailable", "neighbour_unknown"]
DocumentOutcomeKind = Literal[
    "read", "already_read", "restored", "file_missing", "unsafe_file_name", "ambiguous_file_name",
    "unsupported_format", "content_mismatch", "too_large", "encrypted", "extract_failed", "extract_timeout",
]
MediaType = Literal["application/pdf", "image/jpeg"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------- errors

class ActivitiesError(Exception):
    """Base of every error this module raises."""


class ZoneNotFound(ActivitiesError):
    pass


class RowNotFound(ActivitiesError):
    pass


class DocumentNotFound(ActivitiesError):
    pass


class ReviewRefused(ActivitiesError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class ExtractionRefused(ActivitiesError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------- models

class Actor(_Model):
    id: str
    name: str


class VocabularyEntry(_Model):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    label_fr: str
    label_ar: str
    terms: list[str] = Field(min_length=1)


class Cues(_Model):
    forbidden: list[str]
    allowed: list[str]
    conditional: list[str]
    adjacency: list[str]


class Vocabulary(_Model):
    status: Literal["active", "to_confirm", "inactive"]
    version: int
    fingerprint: str
    specification_doc_types: list[str]
    cues: Cues
    entries: list[VocabularyEntry]


class DocumentRead(_Model):
    id: int
    zone_code: int
    zone_document_id: int
    file_name: str
    sha256: str
    page_count: int
    read_at: AwareDatetime
    last_read_at: AwareDatetime
    current: bool


class Page(_Model):
    document_id: int
    number: int = Field(ge=1)
    source: PageSource
    text: str


class _RowRules(_Model):
    """Rules shared by every row shape: condition, partner and quote."""
    kind: RowKind
    other_activity_id: str | None = None
    status: ActivityStatus
    condition: str | None = None
    quote: str

    @model_validator(mode="after")
    def _check_row(self):
        has_condition = self.condition is not None and bool(self.condition.strip())
        if self.status == "conditional" and not has_condition:
            raise ValueError("a conditional row needs a condition")
        if self.status != "conditional" and self.condition is not None:
            raise ValueError("only a conditional row has a condition")
        if self.kind == "activity" and self.other_activity_id is not None:
            raise ValueError("an activity row has no partner activity")
        if self.kind == "adjacency" and self.status == "allowed":
            raise ValueError("an adjacency row cannot be allowed")
        if not QUOTE_MIN <= len(self.quote.strip()) <= QUOTE_MAX:
            raise ValueError(f"the quote must hold {QUOTE_MIN} to {QUOTE_MAX} characters")
        return self


class ActivityRow(_RowRules):
    id: int
    zone_code: int
    activity_id: str
    document_id: int
    page: int
    proposed_by: ProposedBy
    state: RowState
    version: int
    label: str = DRAFT_LABEL
    rule_kind: str = RULE_KIND
    created_at: AwareDatetime
    updated_at: AwareDatetime


class NewRow(_RowRules):
    zone_code: int
    activity_id: str
    document_id: int
    page: int


class RowChanges(_Model):
    """Only the fields that are set apply; `kind` is not editable."""
    activity_id: str | None = None
    other_activity_id: str | None = None
    status: ActivityStatus | None = None
    condition: str | None = None
    page: int | None = None
    quote: str | None = None


class ProposedRow(_RowRules):
    """A row proposed by the clause patterns, before it is stored."""
    activity_id: str
    page: int


class Confirmation(_Model):
    """One attempt of one reviewer to confirm a zone's table."""
    id: int
    zone_code: int
    state: ConfirmationState
    fingerprint: str
    vocabulary_fingerprint: str
    vocabulary_status: str
    row_count: int
    accepted_incomplete: bool
    unread_pages: int
    unread_documents: int
    confirmed_by_id: str
    confirmed_by_name: str
    confirmed_at: AwareDatetime
    nonce: str
    audit_key: str


class ZoneTable(_Model):
    zone_code: int
    label: str = DRAFT_LABEL
    documents: list[DocumentRead]
    page_counts: dict[int, dict[PageSource, int]]
    rows: list[ActivityRow]
    pending_fingerprint: str
    confirmation: Confirmation | None = None
    confirmation_current: bool  # the checks would answer from the active confirmation (same staleness test)
    edited_since_confirmation: bool  # active confirmation exists and the table differs from it
    unread_pages: int
    unread_documents: int
    vocabulary_status: str
    vocabulary_fingerprint: str


class Citation(_Model):
    zone_document_id: int
    document_id: int
    file_name: str
    sha256: str
    page: int
    quote: str
    rule_kind: str = RULE_KIND


class ActivityAnswer(_Model):
    zone_code: int
    query: str
    activity_id: str | None = None
    answer: ActivityAnswerKind
    reason: str | None = None
    stale_because: str | None = None
    conditions: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    candidates: list[str] = Field(default_factory=list)
    confirmation_id: int | None = None
    confirmed_at: AwareDatetime | None = None
    labels: dict[str, str] = Field(default_factory=dict)


class Neighbour(_Model):
    lot_id: int
    activity_id: str | None = None


class AdjacencyFinding(_Model):
    row_id: int
    partner_activity_id: str | None = None
    condition: str | None = None
    citation: Citation
    outcome: FindingOutcome
    why: FindingWhy | None = None
    neighbour_lot_ids: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def _why_only_when_not_evaluable(self):
        if (self.outcome == "not_evaluable") != (self.why is not None):
            raise ValueError("`why` is set when, and only when, the outcome is not_evaluable")
        return self


class NeighbourAnswer(_Model):
    zone_code: int
    lot_id: int
    query: str
    activity_id: str | None = None
    answer: NeighbourAnswerKind
    reason: str | None = None
    stale_because: str | None = None
    reasons: list[str] = Field(default_factory=list)
    findings: list[AdjacencyFinding] = Field(default_factory=list)
    neighbours_checked: int = 0
    confirmation_id: int | None = None
    labels: dict[str, str] = Field(default_factory=dict)


class ZoneDocumentRef(_Model):
    id: int
    zone_code: int
    doc_type: str
    file_name: str


class DocumentOutcome(_Model):
    zone_document_id: int
    file_name: str
    outcome: DocumentOutcomeKind
    pages: int = 0
    ocr_pages: int = 0
    unread_pages: int = 0
    rows_proposed: int = 0
    skipped_clauses: dict[str, int] = Field(default_factory=dict)


class ExtractionReport(_Model):
    zone_code: int
    documents: list[DocumentOutcome]


# ---------------------------------------------------------------- ports

class ZoneDirectory(Protocol):
    def zone_exists(self, zone_code: int) -> bool: ...

    def zone_documents(self, zone_code: int) -> list[ZoneDocumentRef]: ...

    def all_documents(self) -> list[ZoneDocumentRef]:
        """Every document record of every zone and type (the file-name ambiguity check needs all of them)."""
        ...

    def lot_zone(self, lot_id: int) -> int | None: ...


class OcrEngine(Protocol):
    def read_page(self, content: bytes, media_type: MediaType, page_number: int) -> str | None:
        """Text of one page (numbers from 1; a JPEG has one page), or None when nothing could be read."""
        ...


class NeighbourSource(Protocol):
    def neighbours(self, zone_code: int, lot_id: int) -> list[Neighbour] | None:
        """The lot's neighbours with their activities, or None when no such source is available."""
        ...


# ---------------------------------------------------------------- public functions

def _clean_activity(activity: str) -> str:
    cleaned = activity.strip() if isinstance(activity, str) else ""
    if not 1 <= len(cleaned) <= ACTIVITY_QUERY_MAX:
        raise ValueError(f"the activity must hold 1 to {ACTIVITY_QUERY_MAX} characters")
    return cleaned


def get_zone_table(zone_code: int) -> ZoneTable:
    from modules.dalila_activities import service
    return service.get_zone_table(zone_code)


def add_row(new: NewRow, actor: Actor) -> ActivityRow:
    from modules.dalila_activities import service
    return service.add_row(new, actor)


def edit_row(row_id: int, expected_version: int, changes: RowChanges, actor: Actor) -> ActivityRow:
    from modules.dalila_activities import service
    return service.edit_row(row_id, expected_version, changes, actor)


def reject_row(row_id: int, expected_version: int, actor: Actor) -> ActivityRow:
    from modules.dalila_activities import service
    return service.reject_row(row_id, expected_version, actor)


def confirm_zone(zone_code: int, expected_fingerprint: str, actor: Actor, *,
                 accept_incomplete: bool = False) -> Confirmation:
    from modules.dalila_activities import service
    return service.confirm_zone(zone_code, expected_fingerprint, actor, accept_incomplete=accept_incomplete)


def check_activity(zone_code: int, activity: str) -> ActivityAnswer:
    """`ValueError` when the activity, trimmed, is empty or longer than `ACTIVITY_QUERY_MAX`."""
    activity = _clean_activity(activity)
    from modules.dalila_activities import service
    return service.check_activity(zone_code, activity)


def check_neighbours(zone_code: int, lot_id: int, activity: str) -> NeighbourAnswer:
    """`ValueError` when the activity, trimmed, is empty or longer than `ACTIVITY_QUERY_MAX`."""
    activity = _clean_activity(activity)
    from modules.dalila_activities import service
    return service.check_neighbours(zone_code, lot_id, activity)


def extract_zone(zone_code: int, *, documents_dir: Path | None = None,
                 document_id: int | None = None) -> ExtractionReport:
    from modules.dalila_activities import service
    return service.extract_zone(zone_code, documents_dir=documents_dir, document_id=document_id)


def load_vocabulary() -> Vocabulary:
    from modules.dalila_activities import service
    return service.load_vocabulary()


def health() -> ModuleHealth:
    from modules.dalila_activities import service
    return service.health()
