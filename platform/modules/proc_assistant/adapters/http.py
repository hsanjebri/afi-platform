"""proc_assistant HTTP adapter: the Director General's briefing question, and the explicit request for a reminder
draft. Who asks comes from the session (request.state.user), never the body. Error bodies carry no tender data."""
from datetime import date

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from modules.proc_assistant import contract
from modules.proc_assistant.contract import (
    BriefingReply, BriefingRequest, MorningBriefingFacts, ReminderAlertNotFound, ReminderNotAllowed, ReminderRejected,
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


# ---- morning briefing (#88) on screen: the same text the Telegram job sends, read and heard in the app ----
class MorningBriefingView(BaseModel):
    """What the screen shows: the code-built text and its facts. No grounding internals, nothing stored."""
    as_of: date
    text: str
    est_seconds: int
    truncated: bool
    facts: MorningBriefingFacts
    level: str


def _morning(as_of: date | None):
    return contract.compose_morning_briefing(contract.gather_briefing_facts(as_of))


@router.get("/assistant/morning-briefing", response_model=MorningBriefingView)
def get_morning_briefing(request: Request, as_of: date | None = None) -> MorningBriefingView:
    """Today's morning briefing as text, built by code from the day's alerts and risks (no model)."""
    _user(request)
    b = _morning(as_of)
    return MorningBriefingView(as_of=b.as_of, text=b.text, est_seconds=b.est_seconds, truncated=b.truncated,
                               facts=b.facts, level=b.level)


@router.get("/assistant/morning-briefing/audio")
def get_morning_briefing_audio(request: Request, as_of: date | None = None) -> Response:
    """The same briefing spoken (internal level, D1). Held in memory, sent once, never stored or cached."""
    _user(request)
    audio, status = contract.speak_morning_briefing(_morning(as_of))
    if audio is None:
        raise HTTPException(503, {"refused": "La lecture vocale est refusée pour ce niveau.",
                                  "no_voice": "Aucune voix disponible pour le moment."}.get(
                                      status, "La lecture vocale a échoué."))
    return Response(content=audio.audio, media_type=audio.mime_type,
                    headers={"Cache-Control": "no-store", "X-Duration-Ms": str(audio.duration_ms)})
