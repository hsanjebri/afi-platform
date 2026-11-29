"""dalila_learning HTTP adapter: the learning log and its undo, for the Dalila admin console.

Roles are enforced by the API's permission table (app.access); routes here assume the guard has run. Who undoes
always comes from the signed-in user, never from the body. Nothing here learns, publishes or calls a model.
"""
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from modules.dalila_learning import contract
from modules.dalila_learning.contract import (
    AuditPending, InvalidActor, NotPublished, Synonym, SynonymNotFound, SynonymStatus,
)

router = APIRouter(tags=["dalila_learning"])

MAX_LIST = 200


def _actor(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    return user.id


@router.get("/dalila/learning/synonyms", response_model=list[Synonym])
def get_synonyms(status: SynonymStatus | None = None, limit: int = Query(100, ge=1, le=MAX_LIST)) -> list[Synonym]:
    """The learning log, newest first. `staged` ones wait for the night run; only `published` ones can be undone."""
    return contract.list_synonyms(status, limit)


@router.post("/dalila/learning/synonyms/{synonym_id}/undo", response_model=Synonym)
def undo_synonym(synonym_id: int, request: Request):
    """A person withdraws a published synonym at once; its term is blocked for every concept. Audited.

    Answers 202 when the withdrawal took effect but its audit event is still queued (the next call replays it)."""
    by = _actor(request)
    try:
        return contract.undo(synonym_id, by=by)
    except SynonymNotFound:
        raise HTTPException(404, "Synonyme introuvable.") from None
    except NotPublished:
        raise HTTPException(409, "Ce synonyme n'est pas publié : rien à annuler.") from None
    except InvalidActor:
        raise HTTPException(422, "Identité de l'auteur invalide.") from None
    except AuditPending:
        return JSONResponse({"code": "audit_pending"}, status_code=202)
