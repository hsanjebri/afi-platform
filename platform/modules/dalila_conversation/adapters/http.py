"""dalila_conversation HTTP adapter: one turn, one resume and one forget, for a visitor who is not signed in.

The route only translates HTTP to `contract.py` calls. A bad model gives 422 (Pydantic); an agent, tool or store
failure never gives 500, the contract answers with a code-written reply (`model_written=false`).
"""
from fastapi import APIRouter, Header, Path, Response

from modules.dalila_conversation import contract
from modules.dalila_conversation.contract import (
    CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN, ConverseReply, ConverseRequest, ResumeRequest, SpokenReply,
    SpokenRequest,
)

router = APIRouter(prefix="/dalila/conversation", tags=["dalila_conversation"])


@router.get("/languages", response_model=list[str])
def languages() -> list[str]:
    """The languages Dalila speaks (read only; for the admin console, which gates the role)."""
    return list(contract.list_languages())


@router.post("", response_model=ConverseReply)
def converse(request: ConverseRequest) -> ConverseReply:
    """One turn of the guided request flow (public: the visitor has no session)."""
    return contract.converse(request)


@router.post("/spoken", response_model=SpokenReply)
def spoken(request: SpokenRequest) -> SpokenReply:
    """One spoken turn (public): the words the screen already showed, matched to a button or read as typed text,
    and the reply spoken in Dalila's voice when the engines allow it."""
    return contract.converse_spoken(request)


@router.post("/resume", response_model=ConverseReply)
def resume(request: ResumeRequest) -> ConverseReply:
    """The current step of a kept conversation (public: the visitor has no session); never calls the model."""
    return contract.resume(request)


@router.delete("/{conversation_id}", status_code=204)
def forget(conversation_id: str = Path(pattern=CONVERSATION_ID_PATTERN),
           x_device_id: str = Header(pattern=DEVICE_ID_PATTERN)) -> Response:
    """Erase the dialogue state of a device; the header names the device, so another device cannot erase it."""
    contract.forget(x_device_id, conversation_id)
    return Response(status_code=204)
