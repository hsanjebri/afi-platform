"""proc_execution HTTP adapter: penalties and exposure on sample contracts (« simulé »), delivery recording, and the
penalty letter prepared in the trust gate. Who acts comes from the session (request.state.user), never the body."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from modules.proc_drafts.contract import Draft
from modules.proc_execution import contract
from modules.proc_execution.contract import (
    MAX_NOTE_LENGTH, AnalysisInput, AnalysisRejected, ContractNotFound, Delivery, DeliveryRejected,
    ExecutionAnalysis, Exposure, PenaltyLine,
)

router = APIRouter(tags=["execution"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeliveryIn(_Body):
    delivered: date
    confirmed: bool
    note: str | None = Field(None, max_length=MAX_NOTE_LENGTH)


def _user(request: Request):
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Session requise.")
    return user


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, AnalysisRejected):
        return HTTPException(422, str(exc))   # the message is a question back to the person
    return HTTPException(404 if isinstance(exc, ContractNotFound) else 409, str(exc))


class AnalysisIn(_Body):
    """Percentages typed by a person (0–100), or dates; never text from a model."""
    physical_progress: Decimal
    financial_progress: Decimal | None = None
    time_consumed: Decimal | None = None
    start: date | None = None
    duration_days: int | None = Field(None, gt=0)
    as_of: date | None = None
    amount_excl_vat: Decimal | None = Field(None, gt=0)
    daily_rate: str | None = Field(None, max_length=20)


@router.post("/execution/analysis", response_model=ExecutionAnalysis)
def post_analysis(body: AnalysisIn) -> ExecutionAnalysis:
    """Progress versus time consumed (#159), computed by code; status thresholds labelled « interne »."""
    try:
        return contract.analyse(AnalysisInput(**body.model_dump()))
    except (AnalysisRejected, ValueError) as exc:
        raise HTTPException(422, str(exc) if isinstance(exc, AnalysisRejected)
                            else "Taux journalier invalide : quel est le taux du marché (ex. 1/1000) ?") from None


@router.get("/execution/contracts/{ref}/analysis", response_model=ExecutionAnalysis)
def get_contract_analysis(ref: str, as_of: date | None = None) -> ExecutionAnalysis:
    """The analysis of a sample contract from its dates and validated suspensions (« simulé »)."""
    try:
        return contract.analyse_contract(ref, as_of)
    except (ContractNotFound, AnalysisRejected) as exc:
        raise _error(exc) from None


@router.get("/execution/penalties", response_model=list[PenaltyLine])
def get_penalties(as_of: date | None = None) -> list[PenaltyLine]:
    """One line per sample contract, most exposed first. Every line is labelled « simulé »."""
    return contract.penalty_lines(as_of)


@router.get("/execution/exposure", response_model=Exposure)
def get_exposure(as_of: date | None = None) -> Exposure:
    """The sum of the current penalties (« simulé »)."""
    return contract.exposure(as_of)


@router.get("/execution/contracts/{ref}/deliveries", response_model=list[Delivery])
def get_deliveries(ref: str) -> list[Delivery]:
    try:
        return contract.deliveries(ref)
    except ContractNotFound as exc:
        raise _error(exc) from None


@router.post("/execution/contracts/{ref}/deliveries", status_code=201, response_model=PenaltyLine)
def post_delivery(ref: str, body: DeliveryIn, request: Request) -> PenaltyLine:
    """Record the actual delivery date (`confirmed: true`, BF18); returns the recomputed penalty line."""
    user = _user(request)
    try:
        contract.record_delivery(ref, body.delivered, user_id=user.id, user_name=user.display_name,
                                 confirmed=body.confirmed, note=body.note)
        return contract.penalty_line(ref)
    except (ContractNotFound, DeliveryRejected) as exc:
        raise _error(exc) from None


@router.post("/execution/contracts/{ref}/penalty-letter", status_code=201, response_model=Draft)
def post_penalty_letter(ref: str, request: Request) -> Draft:
    """Prepare the penalty letter in the trust gate; it waits as « projet à valider ». Nothing is sent or deducted."""
    user = _user(request)
    try:
        return contract.penalty_letter(ref, created_by=user.id)
    except (ContractNotFound, DeliveryRejected) as exc:
        raise _error(exc) from None


@router.post("/execution/contracts/{ref}/formal-notice", status_code=201, response_model=Draft)
def post_formal_notice(ref: str, request: Request) -> Draft:
    """Prepare the formal notice (« mise en demeure ») from the analysis of a sample contract, on an explicit request.
    404 unknown contract, 409 not eligible (delivered, or no significant delay), 422 missing start or progress.
    It waits as « projet à valider »: nothing is sent, signed or deducted."""
    user = _user(request)
    try:
        return contract.formal_notice(ref, created_by=user.id)
    except (ContractNotFound, DeliveryRejected, AnalysisRejected) as exc:
        raise _error(exc) from None
