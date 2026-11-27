"""audit: Append-only audit trail: who did what, and every human confirmation (BF18) (stub).
"""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from kernel.health import ModuleHealth, stub_health

SCHEMA = 'audit'  # PostgreSQL schema owned by this module
PLANNED = ['record', 'list_events']


class AuditEvent(BaseModel):
    actor: str                      # user id, or "agent"
    action: str                     # e.g. "proc_or.schedule_proposed", "human.confirmed"
    target: str                     # e.g. "tender:12"
    at: datetime
    human_confirmed: bool = False
    details: dict[str, Any] = Field(default_factory=dict)


def record(event: AuditEvent) -> AuditEvent:
    """Append one event."""
    from modules.audit import service
    return service.record(event)


def list_events(target: str | None = None, limit: int = 100) -> list[AuditEvent]:
    """Most recent events, optionally for one target."""
    from modules.audit import service
    return service.list_events(target, limit)


def health() -> ModuleHealth:
    return stub_health(__name__.split('.')[1], SCHEMA, PLANNED)
