"""guards: Safety checks before any model call.

- personal data (names, phones, CIN, RNE) is removed before any model call
- confidential data (offers, evaluation reports, bidder names, estimates) never goes to an
  external model
- documents and web pages are wrapped as data, never treated as instructions
- pseudonyms replace names and references (e.g. "Bidder A") and amounts (placeholders); the
  mapping is stored by guards and never returned
- the outbound scanner runs on every outgoing text payload; audio is not scanned: inference gates
  it by its declared level and the model's clearance
- the egress log records what left AFI as a keyed digest (HMAC-SHA-256, key held by guards),
  never the payload; `payload_digest` is the only way to compute it
- every guards model hides its input in validation errors and keeps texts, names and scopes out of
  its repr; no function returns the mapping or the key

Caller order (record before send): `redact_personal_data` -> `pseudonymise` -> `wrap_untrusted`
(documents) -> `scan_outbound` with the declared level -> `payload_digest` + `record_egress`
(`blocked=not allowed`) -> send only if `allowed` and `record_egress` returned. If recording fails,
nothing is sent. `scan_outbound` never raises for a valid request (a failure is `allowed=False` with a
reason code); every other function returns its result or raises a `GuardsError`. A caller treats both
as "nothing leaves".

Detection is a best-effort second line; the level gate decides.
"""
import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from kernel.data_levels import DataLevel, ModelClearance
from kernel.health import ModuleHealth

SCHEMA = 'guards'  # PostgreSQL schema owned by this module (pseudonym mapping, egress log)

MAX_TEXT_CHARS = 200_000
MAX_PAYLOAD_CHARS = 1_000_000  # digest input
MAX_KNOWN_VALUES = 500  # per list
MAX_KNOWN_VALUE_CHARS = 200
MAX_MATCH_CANDIDATES = 20_000
MAX_REDACTION_PASSES = 3
PLACEHOLDER_PATTERN = r"\[(?:BIDDER|PERSON|AMOUNT|REF)_[A-Z]{1,4}\]"

EGRESS_TASK_PATTERN = r"^[a-z][a-z0-9_]{0,31}\.[a-z][a-z0-9_]{0,63}$"
EGRESS_PROVIDER_PATTERN = r"^[a-z][a-z0-9_]{0,31}$"
EGRESS_MODEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
_DIGIT_RUN = re.compile(r"[0-9]{5,}")

__all__ = [
    "DataLevel", "ModelClearance", "SCHEMA", "PersonalDataKind", "RedactionResult",
    "PseudonymKind", "Pseudonym", "PseudonymiseRequest", "PseudonymisedText", "FindingKind",
    "ScanFinding", "OutboundScanRequest", "OutboundScan", "EgressRecord", "redact_personal_data",
    "pseudonymise", "restore", "scan_outbound", "record_egress", "list_egress", "wrap_untrusted",
    "value_matchable", "label_document", "label_field", "label_fields", "known_fields", "payload_digest", "health",
    "GuardsError", "GuardsUnavailable", "MappingNotFound", "GuardsRefused", "RefusalReason",
    "MAX_TEXT_CHARS", "MAX_PAYLOAD_CHARS", "MAX_KNOWN_VALUES", "MAX_KNOWN_VALUE_CHARS",
    "MAX_MATCH_CANDIDATES", "MAX_REDACTION_PASSES", "PLACEHOLDER_PATTERN", "EGRESS_TASK_PATTERN",
    "EGRESS_PROVIDER_PATTERN", "EGRESS_MODEL_PATTERN",
]


class GuardsError(RuntimeError):
    """Base of every error guards raises on purpose."""


class GuardsUnavailable(GuardsError):
    """Store unreachable, not migrated, timed out, pool exhausted or key missing."""


class MappingNotFound(GuardsError):
    """No stored mapping for the given issue."""


class GuardsRefused(GuardsError):
    """Input over a limit, too complex, metadata rejected or internal failure."""


def _no_digit_run(value: str) -> str:
    if _DIGIT_RUN.search(value):
        raise ValueError("must not contain a run of 5 or more digits")
    return value


_Task = Annotated[str, Field(pattern=EGRESS_TASK_PATTERN)]
_Provider = Annotated[str, Field(pattern=EGRESS_PROVIDER_PATTERN)]
_Model = Annotated[str, Field(pattern=EGRESS_MODEL_PATTERN), AfterValidator(_no_digit_run)]


class _GuardsModel(BaseModel):
    """Base of every guards model: a validation error never prints its input."""
    model_config = ConfigDict(hide_input_in_errors=True)


PersonalDataKind = Literal["name", "phone", "cin", "rne", "email"]


class RedactionResult(_GuardsModel):
    text: str = Field(repr=False)
    removed: dict[PersonalDataKind, int]


PseudonymKind = Literal["bidder", "person", "amount", "reference"]


class Pseudonym(_GuardsModel):
    """A placeholder and its kind. The original value is never carried here."""
    placeholder: str = Field(min_length=1)
    kind: PseudonymKind


class PseudonymiseRequest(_GuardsModel):
    text: str = Field(repr=False)
    scope: str = Field(min_length=1, repr=False)  # e.g. a tender reference: same party, same pseudonym
    known_bidders: list[str] = Field(default_factory=list, repr=False)
    known_persons: list[str] = Field(default_factory=list, repr=False)
    known_references: list[str] = Field(default_factory=list, repr=False)


class PseudonymisedText(_GuardsModel):
    text: str = Field(repr=False)
    mapping_id: str = Field(min_length=1)
    issue_id: str = Field(min_length=1)  # a UUID naming this pseudonymisation call
    pseudonyms: list[Pseudonym] = []

    @model_validator(mode="after")
    def _placeholders_unique(self):
        placeholders = [p.placeholder for p in self.pseudonyms]
        if len(set(placeholders)) != len(placeholders):
            raise ValueError("duplicate placeholders")
        return self


FindingKind = Literal[
    "amount", "bidder_name", "confidential_document_id", "cin", "rne", "phone", "email", "person_name",
]


class ScanFinding(_GuardsModel):
    """Where a sensitive item sits in the text. The matched text is never carried here."""
    kind: FindingKind
    start: int = Field(ge=0)
    end: int

    @model_validator(mode="after")
    def _span_not_empty(self):
        if self.end <= self.start:
            raise ValueError("end must be greater than start")
        return self


class OutboundScanRequest(_GuardsModel):
    text: str = Field(repr=False)
    task: _Task
    model: _Model
    clearance: ModelClearance
    level: DataLevel | None = None  # declared by the caller from the labels; None counts as confidential
    known_bidders: list[str] = Field(default_factory=list, repr=False)
    known_names: list[str] = Field(default_factory=list, repr=False)
    confidential_document_ids: list[str] = Field(default_factory=list, repr=False)


RefusalReason = Literal[
    "level_above_clearance", "personal_data_found", "input_too_large", "known_values_over_limit",
    "input_too_complex", "scanner_error",
]


class OutboundScan(_GuardsModel):
    allowed: bool
    level: DataLevel
    findings: list[ScanFinding] = []
    reasons: list[RefusalReason] = []

    @model_validator(mode="after")
    def _refusal_says_why(self):
        if not self.allowed and not self.reasons:
            raise ValueError("a refusal must give at least one reason")
        return self


class EgressRecord(_GuardsModel):
    """What left AFI: a keyed digest of the payload, never the payload."""
    id: str | None = None
    at: AwareDatetime
    task: _Task
    provider: _Provider
    model: _Model
    level: DataLevel
    mapping_id: str | None = Field(default=None, pattern=_UUID_PATTERN)
    findings: list[FindingKind] = []
    blocked: bool
    replaced: int = Field(0, ge=0)
    payload_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


def value_matchable(value: str) -> bool:
    """False when a known value is too short for redaction and scanning to match (they skip it silently)."""
    from modules.guards import service
    return service.value_matchable(value)


def label_document(document_type: str) -> DataLevel:
    """Level of a document type, by rule; an unknown type is confidential."""
    from modules.guards import service
    return service.label_document(document_type)


def label_field(record_type: str, field: str) -> DataLevel:
    """Level of one field of a record type, by rule; an unknown record type or field is confidential."""
    from modules.guards import service
    return service.label_field(record_type, field)


def label_fields(record_type: str, fields: list[str]) -> DataLevel:
    """Highest level among the fields of a record type; an empty list is confidential."""
    from modules.guards import service
    return service.label_fields(record_type, fields)


def known_fields(record_type: str) -> frozenset[str]:
    """Fields with an explicit level for a record type; empty for an unknown record type. Lets a module check
    that every field of its models was labelled (a missing one would silently stay confidential)."""
    from modules.guards import service
    return service.known_fields(record_type)


def payload_digest(text: str) -> str:
    """Keyed digest (HMAC-SHA-256, hex) of an outgoing payload, for the egress log."""
    from modules.guards import service
    return service.payload_digest(text)


def redact_personal_data(text: str, known_names: list[str] | None = None) -> RedactionResult:
    """Replace personal data with placeholders."""
    from modules.guards import service
    return service.redact_personal_data(text, known_names)


def pseudonymise(request: PseudonymiseRequest) -> PseudonymisedText:
    """Replace names, references and amounts with stable placeholders; the mapping stays in guards."""
    from modules.guards import service
    return service.pseudonymise(request)


def restore(text: str, issued: PseudonymisedText) -> str:
    """Put back the written forms that one pseudonymise call replaced; only its own placeholders."""
    from modules.guards import service
    return service.restore(text, issued)


def scan_outbound(request: OutboundScanRequest) -> OutboundScan:
    """Scan an outgoing text payload and decide whether the model's clearance admits it."""
    from modules.guards import service
    return service.scan_outbound(request)


def record_egress(record: EgressRecord) -> EgressRecord:
    """Append one entry to the egress log."""
    from modules.guards import service
    return service.record_egress(record)


def list_egress(since: datetime | None = None, limit: int = 100) -> list[EgressRecord]:
    """List egress log entries, newest first."""
    from modules.guards import service
    return service.list_egress(since, limit)


def wrap_untrusted(text: str, source: str) -> str:
    """Wrap a document so a model reads it as data, never as instructions."""
    from modules.guards import service
    return service.wrap_untrusted(text, source)


def health() -> ModuleHealth:
    """Module status: `ok` when the store answers and holds its key, else `down`; never raises."""
    from modules.guards import service
    return service.health()
