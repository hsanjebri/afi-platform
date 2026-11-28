"""proc_watch HTTP adapter: the regulatory watch's items and the human decision on them. Who decides always comes
from the session, never from the body.

Roles are enforced by the API's permission table (app.access); the decision route also refuses a role outside the
validators itself, before calling the service. Error bodies never carry item text.
"""
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from modules.proc_watch import contract
from modules.proc_watch.contract import (
    MAX_ENTRIES_PER_PAGE, VALIDATOR_ROLES, Actor, Decision, DecisionConflict, DecisionNotAudited, ItemNotFound,
    ItemStatus, WatchItem, WatchListing,
)

router = APIRouter(tags=["watch"])

MAX_NOTE_LENGTH = 2000  # equal to the service's limit (a test pins it)


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Decision
    note: str | None = Field(None, max_length=MAX_NOTE_LENGTH)

    @field_validator("note")
    @classmethod
    def _note_is_clean_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.replace("\r\n", "\n").replace("\r", "\n")  # a line break is text: newline only
        for char in value:
            code = ord(char)
            if char not in "\t\n" and (code < 32 or 127 <= code < 160 or 0xD800 <= code <= 0xDFFF):
                raise ValueError("Note : caractère de contrôle refusé.")  # the message never carries the text
        return value


def _actor(request: Request) -> Actor:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    return Actor(id=user.id, name=user.display_name, roles=frozenset(user.roles))


@router.get("/watch/items", response_model=WatchListing)
def get_watch_items(status: ItemStatus | None = None,
                    limit: int = Query(50, ge=1, le=MAX_ENTRIES_PER_PAGE)) -> WatchListing:
    """The latest run's digest and the items, newest first. Nothing here is applied: a person decides."""
    return contract.list_items(status=status, limit=limit)


@router.post("/watch/items/{item_id}/decision", response_model=WatchItem)
def post_watch_decision(item_id: int, body: DecisionIn, request: Request) -> WatchItem:
    """Accept or reject a pending item. Accepting changes nothing in the legal corpus or the rules."""
    actor = _actor(request)
    if not VALIDATOR_ROLES & actor.roles:
        raise HTTPException(403, "Seul l'administrateur juridique peut valider un avis.")
    try:
        return contract.decide_item(item_id, body.decision, actor, note=body.note)
    except PermissionError:
        raise HTTPException(403, "Seul l'administrateur juridique peut valider un avis.") from None
    except ItemNotFound:
        raise HTTPException(404, "Élément de veille introuvable.") from None
    except DecisionConflict:
        raise HTTPException(409, "Cet élément est déjà décidé.") from None
    except ValueError:
        raise HTTPException(422, "Note trop longue.") from None
    except DecisionNotAudited:  # the decision is stored; only the audit entry is missing
        raise HTTPException(
            503, "Décision enregistrée, journal indisponible : renvoyez la même décision.") from None
