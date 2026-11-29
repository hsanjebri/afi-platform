"""proc_preparation HTTP adapter: two routes that only translate HTTP into contract calls. Roles are enforced by the
API's permission table (app.access). The estimated amount arrives in the body and is returned only to its sender;
nothing is stored except by the explicit checklist call, which creates a pending draft « projet à valider »."""
from fastapi import APIRouter, HTTPException, Request

from modules.proc_drafts.contract import Draft, DraftNotFound, DraftRejected
from modules.proc_preparation import contract
from modules.proc_preparation.contract import PreparationAnswer, PreparationInput

router = APIRouter(prefix="/preparation", tags=["preparation"])


@router.post("", response_model=PreparationAnswer)
def post_preparation(req: PreparationInput) -> PreparationAnswer:
    """The next question, or the prepared answer. Read only: nothing is written, no model is called."""
    return contract.prepare(req)


@router.post("/checklist", status_code=201, response_model=Draft)
def post_checklist(req: PreparationInput, request: Request) -> Draft:
    """Create the checklist draft of a complete preparation, « projet à valider ». Nothing is launched or sent."""
    user = getattr(request.state, "user", None)
    if user is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    try:
        return contract.create_checklist(req, created_by=user.id)
    except ValueError:
        raise HTTPException(409, "preparation_incomplete") from None
    except DraftNotFound as exc:
        raise HTTPException(404, str(exc)) from None
    except DraftRejected as exc:
        raise HTTPException(409, str(exc)) from None
