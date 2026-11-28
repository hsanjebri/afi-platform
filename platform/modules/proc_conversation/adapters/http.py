"""proc_conversation HTTP adapter: the reset of a conversation. The owner comes from the session, never the body.
The answer is always 204 with no body, so it never tells whether an id exists, expired or belongs to someone else."""
from fastapi import APIRouter, Depends, Response

from modules.identity import contract as identity
from modules.identity.contract import User
from modules.proc_conversation import contract
from modules.proc_conversation.contract import ResetRequest

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post("/conversations/reset", status_code=204)
def reset_conversation(body: ResetRequest, user: User = Depends(identity.current_user)) -> Response:
    """Forget what this account's conversation remembers. Another account's id, an unknown or an expired one is a
    harmless no-op with the same answer."""
    contract.forget(body.assistant, user.id, body.conversation_id)
    return Response(status_code=204)
