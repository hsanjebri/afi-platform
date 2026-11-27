from fastapi import APIRouter

from modules.proc_contracts.contract import TenderLot, TenderStatus, list_tenders

router = APIRouter(tags=["tenders"])


@router.get("/tenders", response_model=list[TenderLot])
def get_tenders(status: TenderStatus | None = None) -> list[TenderLot]:
    """One row per tender lot (AFI tracking sheet 2026)."""
    return list_tenders(status)
