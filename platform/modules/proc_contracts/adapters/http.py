import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

from modules.identity import contract as identity
from modules.identity.contract import SessionRef, SessionRefKeyMissing, User
from modules.proc_contracts.contract import (
    Alert, AlertHistoryEntry, AlertLevel, AlertNotFound, AlertRejected, AlertStatus, EventRejected,
    LifecycleEvent, LocationChange, LocationRejected, LocationStatus, PlanLinkChange, PlanLinkDecision, PlanLinkRejected,
    PlanMatchReport, ReadOnlyStore, RecordedEvent, Step, StoredAlert, TenderLocation, TenderLot, TenderStatus,
    acknowledge_alert, decide_plan_link, get_alert_history, list_alerts, list_events, list_stored_alerts, list_tenders,
    location_history, match_plan, plan_link_history, record_event, set_tender_location,
)

router = APIRouter(tags=["tenders"])
log = logging.getLogger(__name__)


def _session(request: Request) -> SessionRef | None:
    """The keyed session reference, or None when the key is missing: the action is still recorded."""
    try:
        return identity.session_ref(request)
    except SessionRefKeyMissing:
        log.error("SESSION_REF_KEY is missing or too short: action recorded without a session reference")
        return None


@router.get("/tenders", response_model=list[TenderLot])
def get_tenders(status: TenderStatus | None = None, zone: str | None = None, governorate: str | None = None,
                directorate: str | None = None, location_status: LocationStatus | None = None) -> list[TenderLot]:
    """One row per tender lot (AFI tracking sheet 2026), with its zone, governorate and directorate:
    validated by a person, else proposed from the object (`location_status`). Filters match exactly."""
    return list_tenders(status, zone, governorate, directorate, location_status)


class LocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")   # the actor is the session user, never the body

    zone: str | None = None
    governorate: str | None = None
    directorate: str | None = None
    confirmed: bool = False
    note: str | None = None


@router.put("/tenders/{n}/location", response_model=TenderLocation, tags=["tenders"])
def put_location(n: int, body: LocationIn, user: User = Depends(identity.current_user)) -> TenderLocation:
    """A person validates or corrects where tender n is (`confirmed: true`, BF18). Appends a row: the
    previous validations stay in the history."""
    try:
        return set_tender_location(LocationChange(n=n, by=user.id, **body.model_dump()))
    except LocationRejected as e:
        raise HTTPException(422, str(e)) from e
    except ReadOnlyStore as e:
        raise HTTPException(409, str(e)) from e


@router.get("/tenders/{n}/location/history", response_model=list[TenderLocation], tags=["tenders"])
def get_location_history(n: int) -> list[TenderLocation]:
    return location_history(n)


# ---- annual plan vs tracking table (#52) --------------------------------------------
@router.get("/plan/matching", response_model=PlanMatchReport, tags=["plan"])
def get_plan_matching() -> PlanMatchReport:
    """Each tracked tender and the plan line it carries out (confirmed by a person or proposed by code),
    unmatched rows on both sides with a reason, and planned vs actual month per step. Read-only."""
    return match_plan()


class PlanLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")   # the actor is the session user, never the body

    plan_n: int | None                          # None: this tender has no plan line
    confirmed: bool = False
    note: str | None = None


@router.put("/tenders/{n}/plan-link", response_model=PlanLinkDecision, tags=["plan"])
def put_plan_link(n: int, body: PlanLinkIn, user: User = Depends(identity.current_user)) -> PlanLinkDecision:
    """A person decides which plan line tender n carries out (`confirmed: true`, BF18). Appends a row."""
    try:
        return decide_plan_link(PlanLinkChange(n=n, by=user.id, **body.model_dump()))
    except PlanLinkRejected as e:
        raise HTTPException(422, str(e)) from e
    except ReadOnlyStore as e:
        raise HTTPException(409, str(e)) from e


@router.get("/tenders/{n}/plan-link/history", response_model=list[PlanLinkDecision], tags=["plan"])
def get_plan_link_history(n: int) -> list[PlanLinkDecision]:
    return plan_link_history(n)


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
    model_config = ConfigDict(extra="forbid")   # the actor is the session user, never the body

    step: Step
    on: date
    confirmed: bool = False
    correction: bool = False
    note: str | None = None


@router.post("/lots/{lot_id}/events", response_model=RecordedEvent, status_code=201, tags=["events"])
def post_event(lot_id: str, body: StepIn, request: Request, user: User = Depends(identity.current_user)) -> RecordedEvent:
    """Record a completed step. A person must confirm it (`confirmed: true`, BF18)."""
    try:
        return record_event(LifecycleEvent(lot_id=lot_id, recorded_by=user.id, **body.model_dump()),
                            session=_session(request), actor_kind="user")
    except EventRejected as e:
        raise HTTPException(422, str(e)) from e
    except ReadOnlyStore as e:
        raise HTTPException(409, str(e)) from e


@router.get("/lots/{lot_id}/events", response_model=list[RecordedEvent], tags=["events"])
def get_events(lot_id: str) -> list[RecordedEvent]:
    return list_events(lot_id)


# ---- stored alerts (#47, #66) ----------------------------------------------------------
@router.get("/alerts/stored", response_model=list[StoredAlert], tags=["alerts"])
def get_stored_alerts(status: AlertStatus | None = None, level: AlertLevel | None = None,
                      n: int | None = None) -> list[StoredAlert]:
    """Alerts stored by the daily sync, with their status; unresolved and most severe first."""
    return list_stored_alerts(status, level, n)


@router.get("/alerts/{alert_id}/history", response_model=list[AlertHistoryEntry], tags=["alerts"])
def get_stored_alert_history(alert_id: int) -> list[AlertHistoryEntry]:
    try:
        return get_alert_history(alert_id)
    except AlertNotFound as e:
        raise HTTPException(404, str(e)) from e


class AcknowledgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")   # the actor is the session user, never the body

    note: str | None = None


@router.post("/alerts/{alert_id}/acknowledge", response_model=StoredAlert, tags=["alerts"])
def post_acknowledge(alert_id: int, body: AcknowledgeIn, request: Request,
                     user: User = Depends(identity.current_user)) -> StoredAlert:
    """A person acknowledges the alert. Only its status and history change: nothing is sent,
    notified or approved (BF18)."""
    try:
        return acknowledge_alert(alert_id, user.id, body.note, session=_session(request), actor_kind="user")
    except AlertNotFound as e:
        raise HTTPException(404, str(e)) from e
    except AlertRejected as e:  # resolved or already acknowledged: the current state forbids it
        raise HTTPException(409, str(e)) from e
    except ReadOnlyStore as e:
        raise HTTPException(409, str(e)) from e
