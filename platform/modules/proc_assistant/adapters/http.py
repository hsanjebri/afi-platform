"""proc_assistant HTTP adapter: the Director General's briefing question, and the explicit request for a reminder
draft. Who asks comes from the session (request.state.user), never the body. Error bodies carry no tender data."""
from fastapi import APIRouter, HTTPException, Request

from modules.proc_assistant import contract
from modules.proc_assistant.contract import (
    BriefingReply, BriefingRequest, ReminderAlertNotFound, ReminderNotAllowed, ReminderRejected,
)

router = APIRouter(tags=["assistant"])


def _user(request: Request):
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Session requise.")
    return user


@router.post("/assistant/briefing", response_model=BriefingReply)
def post_briefing(body: BriefingRequest, request: Request) -> BriefingReply:
    """Answer a question or a topic with code-built facts; with `reminder_alert_id`, prepare a reminder draft
    (« projet à valider ») for an account holding a drafting role. Nothing is validated or sent."""
    user = _user(request)
    try:
        return contract.brief(body, actor_id=user.id, actor_roles=frozenset(user.roles))
    except ReminderNotAllowed:
        raise HTTPException(403, "Votre profil ne permet pas de préparer une relance.") from None
    except ReminderAlertNotFound:
        raise HTTPException(404, "Alerte introuvable.") from None
    except ReminderRejected:
        raise HTTPException(409, "Cette alerte ne peut pas donner lieu à une relance.") from None
