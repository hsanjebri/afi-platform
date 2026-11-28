"""dalila_activities HTTP adapter: the zone table review and the activity checks. Who decides comes from the session.

Roles are enforced by the API's permission table (app.access); routes here assume the guard has run and read the
signed-in user from request.state.user. Errors carry a reason code, never document text. Nothing is sent or notified.
"""
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

from modules.audit.contract import AuditRejected, AuditWriteFailed
from modules.dalila_activities import contract
from modules.dalila_activities.contract import (
    Actor, ActivityAnswer, ActivityRow, Confirmation, DocumentNotFound, ExtractionRefused, NeighbourAnswer, NewRow,
    ReviewRefused, RowChanges, RowNotFound, ZoneNotFound, ZoneTable,
)

router = APIRouter(prefix="/dalila/activities", tags=["dalila_activities"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EditIn(_Body):
    row_id: int
    expected_version: int
    changes: RowChanges


class RejectIn(_Body):
    row_id: int
    expected_version: int


class ConfirmIn(_Body):
    zone_code: int
    expected_fingerprint: str
    accept_incomplete: bool = False


def _actor(request: Request) -> Actor:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    return Actor(id=user.id, name=user.display_name)


def _refused(exc: Exception) -> HTTPException:
    """Maps this module's errors to statuses; messages are fixed text or reason codes, never document text."""
    if isinstance(exc, ZoneNotFound):
        return HTTPException(404, {"reason": "zone_not_found"})
    if isinstance(exc, RowNotFound):
        return HTTPException(404, {"reason": "row_not_found"})
    if isinstance(exc, DocumentNotFound):
        return HTTPException(404, {"reason": "document_not_found"})
    if isinstance(exc, (ReviewRefused, ExtractionRefused)):
        return HTTPException(409, {"reason": exc.reason})
    if isinstance(exc, (AuditWriteFailed, AuditRejected)):
        return HTTPException(503, {"reason": "audit_unavailable"})
    return HTTPException(422, {"reason": "invalid_request"})  # ValueError: the text may quote the input


_HANDLED = (ZoneNotFound, RowNotFound, DocumentNotFound, ReviewRefused, ExtractionRefused, AuditWriteFailed,
            AuditRejected, ValueError)


@router.get("/zone", response_model=ZoneTable)
def get_zone(zone_code: int) -> ZoneTable:
    """The zone's rows, « projet à valider », with the fingerprint to send back on confirmation."""
    try:
        return contract.get_zone_table(zone_code)
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.post("/rows", response_model=ActivityRow)
def post_row(body: NewRow, request: Request) -> ActivityRow:
    actor = _actor(request)
    try:
        return contract.add_row(body, actor)
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.post("/rows/edit", response_model=ActivityRow)
def post_row_edit(body: EditIn, request: Request) -> ActivityRow:
    actor = _actor(request)
    changes = RowChanges(**body.changes.model_dump(exclude_unset=True))  # only what the client sent
    try:
        return contract.edit_row(body.row_id, body.expected_version, changes, actor)
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.post("/rows/reject", response_model=ActivityRow)
def post_row_reject(body: RejectIn, request: Request) -> ActivityRow:
    actor = _actor(request)
    try:
        return contract.reject_row(body.row_id, body.expected_version, actor)
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.post("/zone/confirm", response_model=Confirmation)
def post_zone_confirm(body: ConfirmIn, request: Request) -> Confirmation:
    actor = _actor(request)
    try:
        return contract.confirm_zone(body.zone_code, body.expected_fingerprint, actor,
                                     accept_incomplete=body.accept_incomplete)
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.get("/check", response_model=ActivityAnswer)
def get_check(zone_code: int, activity: str = Query(...)) -> ActivityAnswer:
    try:
        return contract.check_activity(zone_code, activity)
    except _HANDLED as exc:
        raise _refused(exc) from None


@router.get("/neighbour-check", response_model=NeighbourAnswer)
def get_neighbour_check(zone_code: int, lot_id: int, activity: str = Query(...)) -> NeighbourAnswer:
    try:
        return contract.check_neighbours(zone_code, lot_id, activity)
    except _HANDLED as exc:
        raise _refused(exc) from None
