"""dalila_data HTTP adapter: a person corrects a knowledge entry and can undo it, for the Dalila admin console.

Roles are enforced by the API's permission table (app.access); routes here assume the guard has run. Who edits always
comes from the signed-in user, never from the body. Refusals carry a fixed reason code, never the input text, and no
route reads or returns the raw knowledge table. No model is called.
"""
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from modules.dalila_data import contract
from modules.dalila_data.contract import KnowledgeEdit, KnowledgeEditAuditPending, KnowledgeEditRefused

router = APIRouter(tags=["dalila_data"])

MAX_LIST = 200
_STATUS = {"unknown_edit": 404, "already_undone": 409}  # every other reason is a 422
# transport guards only: the real bounds (and their reason codes) belong to the contract
_WIRE_TEXT = 20_000
_WIRE_KEYWORDS = 100


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnowledgeEditIn(_Body):
    entry_id: str = Field(max_length=40)
    question: str = Field(max_length=_WIRE_TEXT)
    answer: str = Field(max_length=_WIRE_TEXT)
    keywords: list[str] = Field(default_factory=list, max_length=_WIRE_KEYWORDS)


def _actor(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    return user.id


def _refused(refusal: KnowledgeEditRefused) -> HTTPException:
    return HTTPException(_STATUS.get(refusal.reason, 422), {"reason": refusal.reason})


@router.get("/dalila/knowledge/edits", response_model=list[KnowledgeEdit])
def get_edits(entry_id: str | None = Query(None, max_length=40),
              limit: int = Query(50, ge=1, le=MAX_LIST)) -> list[KnowledgeEdit]:
    """Edits newest first, undone ones included."""
    return contract.list_knowledge_edits(entry_id, limit)


@router.post("/dalila/knowledge/edits", status_code=201, response_model=KnowledgeEdit)
def post_edit(body: KnowledgeEditIn, request: Request):
    """Correct an entry. Answers 202 when the edit is stored but its audit event is still queued."""
    by = _actor(request)
    try:
        return contract.propose_knowledge_edit(body.entry_id, body.question, body.answer, body.keywords, by=by,
                                               now=datetime.now(UTC))
    except KnowledgeEditRefused as refusal:
        raise _refused(refusal) from None
    except KnowledgeEditAuditPending:
        return JSONResponse({"code": "audit_pending"}, status_code=202)


@router.post("/dalila/knowledge/edits/{edit_id}/undo", response_model=KnowledgeEdit)
def undo_edit(edit_id: str, request: Request):
    by = _actor(request)
    try:
        return contract.undo_knowledge_edit(edit_id, by=by, now=datetime.now(UTC))
    except KnowledgeEditRefused as refusal:
        raise _refused(refusal) from None
    except KnowledgeEditAuditPending:
        return JSONResponse({"code": "audit_pending"}, status_code=202)
