"""proc_evaluation HTTP adapter: one read-only route that turns HTTP into a contract call. Roles are enforced by the
API's permission table (app.access). Nothing is decided or written here: the table never names, ranks or recommends
a winner, and the committee decides (BF18)."""
from datetime import date

from fastapi import APIRouter, HTTPException, Request

from modules.proc_evaluation import contract
from modules.proc_evaluation.contract import EvaluationTable, LotUnknown

router = APIRouter(tags=["evaluation"])


@router.get("/lots/{lot_id}/evaluation", response_model=EvaluationTable)
def get_evaluation(lot_id: str, request: Request, as_of: date | None = None) -> EvaluationTable:
    """The offers of one lot side by side, with anomaly flags. Read only: no model is called."""
    if getattr(request.state, "user", None) is None:  # the global guard sets it on every non-public route
        raise HTTPException(401, "Session requise.")
    try:
        return contract.evaluation_table(lot_id, as_of)
    except LotUnknown:
        raise HTTPException(404, "Lot inconnu.") from None
    except ValueError:
        raise HTTPException(503, "paramètres de dépistage du catalogue invalides") from None
