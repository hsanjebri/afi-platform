"""dalila_sources HTTP adapter: the review queue of the sources reader. Who decides always comes from the session.

Roles are enforced by the API's permission table (app.access); routes here assume the guard has run and read the
signed-in user from request.state.user. No route fetches, sends or notifies anything.
"""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

from modules.dalila_sources import contract
from modules.dalila_sources.contract import (
    DecisionConflict, DecisionNotRecorded, DecisionResult, DocumentDetail, DocumentNotFound, DocumentState,
    DocumentSummary, RunReport, SourceStatus,
)

router = APIRouter(tags=["dalila_sources"])

_CONFLICT_MESSAGES = {
    "already_decided": "Ce document a déjà fait l'objet d'une décision pour ce tour de revue.",
    "superseded": "Une version plus récente de ce document existe.",
    "inactive": "La source de ce document n'est plus active.",
    "not_flagged": "Ce document n'est pas signalé.",
}


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DecisionIn(_Body):
    decision: Literal["confirmed", "rejected"]


def _decider(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    return user.id


@router.get("/dalila/sources", response_model=list[SourceStatus])
def get_sources() -> list[SourceStatus]:
    return contract.list_sources()


@router.get("/dalila/sources/runs", response_model=list[RunReport])
def get_runs(limit: int = Query(20, ge=1, le=100)) -> list[RunReport]:
    return contract.list_runs(limit)


@router.get("/dalila/sources/documents", response_model=list[DocumentSummary])
def get_documents(state: DocumentState | None = "flagged", limit: int = Query(50, ge=1, le=200)) -> list[DocumentSummary]:
    """Flagged documents by default: the ones waiting for a person."""
    return contract.list_documents(state, limit)


@router.get("/dalila/sources/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: str) -> DocumentDetail:
    try:
        return contract.get_document(document_id)
    except DocumentNotFound:
        raise HTTPException(404, "Document introuvable.") from None


@router.post("/dalila/sources/documents/{document_id}/decision", response_model=DecisionResult)
def decide_document(document_id: str, body: DecisionIn, request: Request) -> DecisionResult:
    """A person confirms or rejects a flagged document. Answers 200 even when indexing did not happen or failed:
    read `indexed` and `index_outcome`."""
    decided_by = _decider(request)
    try:
        return contract.decide_document(document_id, body.decision, decided_by)
    except DocumentNotFound:
        raise HTTPException(404, "Document introuvable.") from None
    except DecisionConflict as exc:
        raise HTTPException(409, {"code": exc.reason, "message": _CONFLICT_MESSAGES[exc.reason]}) from None
    except DecisionNotRecorded:
        raise HTTPException(503, "Décision non enregistrée : journal d'audit indisponible.") from None
