from datetime import date

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from modules.proc_contracts.contract import (
    Alert, AlertLevel, EventRejected, LifecycleEvent, ReadOnlyStore, RecordedEvent, Step, TenderLot,
    TenderStatus, list_alerts, list_events, list_tenders, record_event,
)

router = APIRouter(tags=["tenders"])


@router.get("/tenders", response_model=list[TenderLot])
def get_tenders(status: TenderStatus | None = None) -> list[TenderLot]:
    """One row per tender lot (AFI tracking sheet 2026)."""
    return list_tenders(status)


@router.get("/alerts", response_model=list[Alert], tags=["alerts"])
def get_alerts(level: list[AlertLevel] | None = Query(None), n: int | None = None,
               as_of: date | None = None) -> list[Alert]:
    """Active alerts, most severe first (J120, J60 / J120-45 / J90 checkpoints, art. 72).
    Informational only: nothing is sent to anyone."""
    return list_alerts(as_of, level, n)


@router.get("/tenders/{n}/alerts", response_model=list[Alert], tags=["alerts"])
def get_tender_alerts(n: int, as_of: date | None = None) -> list[Alert]:
    return list_alerts(as_of, None, n)


class StepIn(BaseModel):
    step: Step
    on: date
    recorded_by: str
    confirmed: bool = False
    correction: bool = False
    note: str | None = None


@router.post("/lots/{lot_id}/events", response_model=RecordedEvent, status_code=201, tags=["events"])
def post_event(lot_id: str, body: StepIn) -> RecordedEvent:
    """Record a completed step. A person must confirm it (`confirmed: true`, BF18)."""
    try:
        return record_event(LifecycleEvent(lot_id=lot_id, **body.model_dump()))
    except EventRejected as e:
        raise HTTPException(422, str(e)) from e
    except ReadOnlyStore as e:
        raise HTTPException(409, str(e)) from e


@router.get("/lots/{lot_id}/events", response_model=list[RecordedEvent], tags=["events"])
def get_events(lot_id: str) -> list[RecordedEvent]:
    return list_events(lot_id)
