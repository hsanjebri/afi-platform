"""guards: Safety checks before any model call (stub).

- personal data (names, phones, CIN, RNE) is removed before any model call
- confidential data (offers, evaluation reports, bidder names, estimates) never goes to an
  external model
- documents and web pages are wrapped as data, never treated as instructions
- pseudonyms replace names and references (e.g. "Bidder A") and amounts (placeholders); the
  mapping is stored by guards and never returned
- the outbound scanner runs on every outgoing text payload; audio is not scanned: inference gates
  it by its declared level and the model's clearance
- the egress log records what left AFI as a hash, never the payload
"""
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from kernel.data_levels import DataLevel, ModelClearance
from kernel.health import ModuleHealth, stub_health

SCHEMA = 'guards'  # PostgreSQL schema owned by this module (pseudonym mapping, egress log)
PLANNED = [
    'redact_personal_data', 'pseudonymise', 'restore', 'scan_outbound', 'record_egress', 'list_egress',
    'wrap_untrusted',
]

__all__ = [
    "DataLevel", "ModelClearance", "SCHEMA", "PLANNED", "PersonalDataKind", "RedactionResult",
    "PseudonymKind", "Pseudonym", "PseudonymiseRequest", "PseudonymisedText", "FindingKind",
    "ScanFinding", "OutboundScanRequest", "OutboundScan", "EgressRecord", "redact_personal_data",
    "pseudonymise", "restore", "scan_outbound", "record_egress", "list_egress", "wrap_untrusted",
    "health",
]


PersonalDataKind = Literal["name", "phone", "cin", "rne", "email"]


class RedactionResult(BaseModel):
    text: str
    removed: dict[PersonalDataKind, int]


PseudonymKind = Literal["bidder", "person", "amount", "reference"]


class Pseudonym(BaseModel):
    """A placeholder and its kind. The original value is never carried here."""
    placeholder: str = Field(min_length=1)
    kind: PseudonymKind


class PseudonymiseRequest(BaseModel):
    text: str
    scope: str = Field(min_length=1)  # e.g. a tender reference: same party, same pseudonym across calls
    known_bidders: list[str] = []


class PseudonymisedText(BaseModel):
    text: str
    mapping_id: str = Field(min_length=1)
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


class ScanFinding(BaseModel):
    """Where a sensitive item sits in the text. The matched text is never carried here."""
    kind: FindingKind
    start: int = Field(ge=0)
    end: int

    @model_validator(mode="after")
    def _span_not_empty(self):
        if self.end <= self.start:
            raise ValueError("end must be greater than start")
        return self


class OutboundScanRequest(BaseModel):
    text: str
    task: str = Field(min_length=1)
    model: str = Field(min_length=1)
    clearance: ModelClearance
    known_bidders: list[str] = []
    confidential_document_ids: list[str] = []


class OutboundScan(BaseModel):
    allowed: bool
    level: DataLevel
    findings: list[ScanFinding] = []
    reasons: list[str] = []

    @model_validator(mode="after")
    def _refusal_says_why(self):
        if not self.allowed and not self.reasons:
            raise ValueError("a refusal must give at least one reason")
        return self


class EgressRecord(BaseModel):
    """What left AFI: a hash of the payload, never the payload."""
    id: str | None = None
    at: AwareDatetime
    task: str
    provider: str
    model: str
    level: DataLevel
    mapping_id: str | None = None
    findings: list[FindingKind] = []
    blocked: bool
    payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def redact_personal_data(text: str) -> RedactionResult:
    """Replace personal data with placeholders."""
    from modules.guards import service
    return service.redact_personal_data(text)


def pseudonymise(request: PseudonymiseRequest) -> PseudonymisedText:
    """Replace names, references and amounts with stable placeholders; the mapping stays in guards."""
    from modules.guards import service
    return service.pseudonymise(request)


def restore(text: str, mapping_id: str) -> str:
    """Put the original values back into a text, using the stored mapping."""
    from modules.guards import service
    return service.restore(text, mapping_id)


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
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
