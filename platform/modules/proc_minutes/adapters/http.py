"""proc_minutes HTTP adapter: thin routes. Who acts always comes from the session, never from the body. Roles are
enforced by the API's permission table (app.access). The Word document is the one of the drafts queue
(GET /drafts/{id}/document)."""
from datetime import date

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from modules.proc_contracts.contract import CommitteeBody, EventRejected, ReadOnlyStore, RecordedEvent
from modules.proc_drafts.contract import Actor, Draft, DraftNotFound, DraftRejected
from modules.proc_minutes import contract

router = APIRouter(prefix="/minutes", tags=["minutes"])


class MinutesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lot_ids: list[str] = Field(min_length=1, max_length=50)      # given by the person, never guessed from the text
    session_body: CommitteeBody
    held_on: date
    transcript: str = Field(min_length=1, max_length=contract.MAX_TRANSCRIPT_CHARS)


def _actor(request: Request) -> Actor:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    return Actor(id=user.id, name=user.display_name)


@router.post("/drafts", status_code=201, response_model=Draft)
def post_minutes_draft(body: MinutesIn, request: Request) -> Draft:
    """Prepare the minutes from a text transcript. Nothing is recorded: the draft waits as « projet à valider »."""
    actor = _actor(request)
    try:
        return contract.draft_minutes_from_transcript(body.lot_ids, body.transcript, body.session_body, body.held_on,
                                                      created_by=actor.id)
    except contract.MinutesRefused as exc:
        raise HTTPException(422, str(exc)) from None
    except DraftRejected as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/recordings", status_code=501)
def post_recording() -> None:
    """Audio is refused until a local speech-to-text exists: a confidential recording never goes to an outside engine."""
    raise HTTPException(501, "Transcription locale indisponible : fournissez la transcription en texte.")


@router.post("/drafts/{draft_id}/steps/{index}/confirm", response_model=RecordedEvent)
def post_confirm(draft_id: int, index: int, request: Request) -> RecordedEvent:
    """The signed-in person accepts one proposed date: it is recorded in the life cycle under their name."""
    try:
        return contract.confirm_proposed_step(draft_id, index, _actor(request))
    except DraftNotFound as exc:
        raise HTTPException(404, str(exc)) from None
    except (DraftRejected, EventRejected) as exc:
        raise HTTPException(409, str(exc)) from None
    except ReadOnlyStore as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/drafts/{draft_id}/steps/{index}/reject", response_model=Draft)
def post_reject(draft_id: int, index: int, request: Request) -> Draft:
    """The signed-in person rejects one proposed date: nothing is recorded."""
    try:
        return contract.reject_proposed_step(draft_id, index, _actor(request))
    except DraftNotFound as exc:
        raise HTTPException(404, str(exc)) from None
    except DraftRejected as exc:
        raise HTTPException(409, str(exc)) from None
