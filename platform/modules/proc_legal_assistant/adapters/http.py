"""proc_legal_assistant HTTP adapter: one read-only route. The answer is written by code; tender risk is shown only to the
roles that may read the risk endpoint. The signed-in user owns the conversation the answer continues."""
from fastapi import APIRouter, Depends

from modules.identity import contract as identity
from modules.identity.contract import User
from modules.proc_legal_assistant import contract
from modules.proc_legal_assistant.contract import RISK_READERS, AskRequest, AssistantAnswer

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post("/ask", response_model=AssistantAnswer)
def ask(req: AskRequest, user: User = Depends(identity.current_user)) -> AssistantAnswer:
    """Answer one procurement question from code-owned facts; nothing is written, references are remembered per user."""
    return contract.ask(req, can_read_risk=bool(set(user.roles) & RISK_READERS), owner_id=user.id)
