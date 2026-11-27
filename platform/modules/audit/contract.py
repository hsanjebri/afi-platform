"""audit: Append-only trail written by every module (stub).

Records who did what, the sources used, the calculation done by code (with the rule or code
version), and the human validation: every award, approval, signature, notification or payment
needs one (BF18).
"""
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'audit'  # PostgreSQL schema owned by this module
PLANNED = ['record', 'get_event', 'list_events']

ActorKind = Literal["user", "agent", "api_client", "system"]
SourceKind = Literal["article", "rule", "document", "record", "web", "model"]


class SourceRef(BaseModel):
    kind: SourceKind
    ref: str = Field(min_length=1)
    version: str | None = Field(None, min_length=1)  # required for articles

    @model_validator(mode="after")
    def _check_version(self) -> "SourceRef":
        if self.version is not None and not self.version.strip():
            raise ValueError("version must not be blank")
        if self.kind == "article" and self.version is None:
            raise ValueError("an article source must carry its version")
        return self


class Calculation(BaseModel):
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)  # rule or code version
    inputs: dict[str, Any] = Field(default_factory=dict)
    output: Any = None


class Validation(BaseModel):
    by: str = Field(min_length=1)
    at: AwareDatetime
    decision: Literal["confirmed", "rejected"]
    comment: str | None = None


class AuditEvent(BaseModel):
    id: str | None = None           # set by record()
    at: AwareDatetime
    actor: str = Field(min_length=1)  # user id, API client id, "agent" or "system"
    actor_kind: ActorKind
    module: str = Field(min_length=1)
    action: str = Field(min_length=1)  # e.g. "proc_or.schedule_proposed", "human.confirmed"
    target: str                     # e.g. "tender:12"
    sources: list[SourceRef] = Field(default_factory=list)
    calculation: Calculation | None = None
    validation: Validation | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @property
    def human_confirmed(self) -> bool:
        return self.validation is not None and self.validation.decision == "confirmed"


def record(event: AuditEvent) -> AuditEvent:
    """Append one event; returns it with `id` set."""
    from modules.audit import service
    return service.record(event)


def get_event(event_id: str) -> AuditEvent | None:
    """One event by id, or None."""
    from modules.audit import service
    return service.get_event(event_id)


def list_events(target: str | None = None, *, module: str | None = None,
                limit: int = 100) -> list[AuditEvent]:
    """Most recent events, optionally for one target and/or one module."""
    from modules.audit import service
    return service.list_events(target, module=module, limit=limit)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
