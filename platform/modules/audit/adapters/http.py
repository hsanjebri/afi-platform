from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from modules.audit.contract import AuditEntry, AuditEvent, get_event, list_events, render_line

router = APIRouter(tags=["audit"])

Lang = Literal["fr", "ar"]


def _entry(event: AuditEvent, lang: Lang) -> AuditEntry:
    return AuditEntry(**event.model_dump(), line=render_line(event, lang))


@router.get("/audit/events", response_model=list[AuditEntry])
def get_audit_events(target: str | None = None, module: str | None = None,
                     limit: int = Query(100, ge=1, le=1000), lang: Lang = "fr") -> list[AuditEntry]:
    """Most recent audit entries, newest first, each with a one-line text. Read only."""
    return [_entry(e, lang) for e in list_events(target, module=module, limit=limit)]


@router.get("/audit/events/{event_id}", response_model=AuditEntry)
def get_audit_event(event_id: str, lang: Lang = "fr") -> AuditEntry:
    event = get_event(event_id)
    if event is None:
        raise HTTPException(404, "audit entry not found")
    return _entry(event, lang)
