"""proc_drafts HTTP adapter: the trust gate's queue. Who acts always comes from the session, never from the body.

Roles are enforced by the API's permission table (app.access); routes here assume the guard has run and read the
signed-in user from request.state.user.
"""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from modules.proc_drafts import contract
from modules.proc_drafts.contract import (
    MAX_TEXT_LENGTH, Actor, Draft, DraftKind, DraftNotFound, DraftRejected, DraftStatus, DraftWithHistory,
)

router = APIRouter(tags=["drafts"])

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReminderIn(_Body):
    alert_id: int = Field(ge=1)


class OpeningIn(_Body):
    tender_n: int


class SynthesisIn(_Body):
    pass


class EditIn(_Body):
    changes: dict[str, str] = Field(min_length=1)
    note: str | None = Field(None, max_length=MAX_TEXT_LENGTH)


class DecisionIn(_Body):
    note: str | None = Field(None, max_length=MAX_TEXT_LENGTH)


def _actor(request: Request) -> Actor:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    return Actor(id=user.id, name=user.display_name)


def _roles(request: Request) -> list[str]:
    user = getattr(request.state, "user", None)
    return list(user.roles) if user is not None else []


def _refuse_unreadable(kind: DraftKind, request: Request) -> None:
    if not contract.may_read(kind, _roles(request)):
        raise HTTPException(403, "Votre profil ne permet pas de lire ce projet.")


def _errors(exc: Exception) -> HTTPException:
    if isinstance(exc, DraftNotFound):
        return HTTPException(404, str(exc))
    return HTTPException(409, str(exc))


@router.get("/drafts", response_model=list[Draft])
def get_drafts(request: Request, status: DraftStatus | None = None, kind: DraftKind | None = None,
               target: str | None = None, limit: int = Query(100, ge=1, le=500)) -> list[Draft]:
    """The queue, newest first. Pending drafts are « projet à valider ». Kinds that hold risk scores are listed
    only to the roles allowed to read them."""
    if kind is not None:
        _refuse_unreadable(kind, request)
    roles = _roles(request)
    return [d for d in contract.list_drafts(status, kind, target, limit) if contract.may_read(d.kind, roles)]


@router.get("/drafts/{draft_id}", response_model=DraftWithHistory)
def get_draft(draft_id: int, request: Request) -> DraftWithHistory:
    found = contract.get_draft(draft_id)
    if found is None:
        raise HTTPException(404, "Projet introuvable.")
    _refuse_unreadable(found.draft.kind, request)
    return found


@router.get("/drafts/{draft_id}/document")
def get_document(draft_id: int, request: Request) -> Response:
    """The Word document, built by code. Downloading it sends nothing to anyone."""
    found = contract.get_draft(draft_id)
    if found is not None:
        _refuse_unreadable(found.draft.kind, request)
    try:
        name, data = contract.render_document(draft_id)
    except DraftNotFound as exc:
        raise HTTPException(404, str(exc)) from None
    return Response(data, media_type=DOCX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/drafts/reminders", status_code=201, response_model=Draft)
def post_reminder(body: ReminderIn, request: Request) -> Draft:
    """Prepare a reminder letter from a stored alert. It waits as « projet à valider »."""
    actor = _actor(request)
    try:
        return contract.reminder_from_alert(body.alert_id, created_by=actor.id)
    except (DraftNotFound, DraftRejected) as exc:
        raise _errors(exc) from None


@router.post("/drafts/opening-checklists", status_code=201, response_model=Draft)
def post_opening_checklist(body: OpeningIn, request: Request) -> Draft:
    """Prepare the opening checklist of a tender. It waits as « projet à valider »."""
    actor = _actor(request)
    try:
        return contract.opening_checklist_from_tender(body.tender_n, created_by=actor.id)
    except (DraftNotFound, DraftRejected) as exc:
        raise _errors(exc) from None


@router.post("/drafts/opening-minutes", status_code=201, response_model=Draft)
def post_opening_minutes(body: OpeningIn, request: Request) -> Draft:
    """Prepare the minutes of a tender's opening session. It waits as « projet à valider »."""
    actor = _actor(request)
    try:
        return contract.opening_minutes_from_tender(body.tender_n, created_by=actor.id)
    except (DraftNotFound, DraftRejected) as exc:
        raise _errors(exc) from None


@router.post("/drafts/dg-syntheses", status_code=201, response_model=Draft)
def post_dg_synthesis(body: SynthesisIn, request: Request) -> Draft:
    """Prepare the synthesis for the Director General from the platform's own figures. It waits as « projet à valider »."""
    actor = _actor(request)
    try:
        return contract.dg_synthesis(created_by=actor.id)
    except (DraftNotFound, DraftRejected) as exc:
        raise _errors(exc) from None


@router.post("/drafts/{draft_id}/edit", response_model=Draft)
def post_edit(draft_id: int, body: EditIn, request: Request) -> Draft:
    """Change the wording (recipient, subject, extra paragraph). Computed values are refused."""
    try:
        return contract.edit_draft(draft_id, body.changes, _actor(request), note=body.note)
    except (DraftNotFound, DraftRejected) as exc:
        raise _errors(exc) from None


def _decide(draft_id: int, body: DecisionIn, request: Request, decision: Literal["validated", "discarded"]) -> Draft:
    fn = contract.validate_draft if decision == "validated" else contract.discard_draft
    try:
        return fn(draft_id, _actor(request), note=body.note)
    except (DraftNotFound, DraftRejected) as exc:
        raise _errors(exc) from None


@router.post("/drafts/{draft_id}/validate", response_model=Draft)
def post_validate(draft_id: int, body: DecisionIn, request: Request) -> Draft:
    """Validate: ready for a person to sign and send. Rassed sends nothing (BF18)."""
    return _decide(draft_id, body, request, "validated")


@router.post("/drafts/{draft_id}/discard", response_model=Draft)
def post_discard(draft_id: int, body: DecisionIn, request: Request) -> Draft:
    return _decide(draft_id, body, request, "discarded")
