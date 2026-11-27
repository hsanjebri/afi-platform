from datetime import date, datetime, timedelta

from modules.proc_contracts.contract import TenderLot

AS_OF = date(2026, 11, 27)


def d(offset: int) -> datetime:
    """Datetime at AS_OF + offset days."""
    return datetime.combine(AS_OF + timedelta(days=offset), datetime.min.time())


def lot(n: int, status: str, lot_index: int | None = None, j120: int | None = None, **steps: int) -> TenderLot:
    """Lot with step dates given as day offsets from AS_OF; j120 defaults to opening + 121."""
    dates = {k: d(v) for k, v in steps.items()}
    if j120 is None and "opening" in steps:
        j120 = steps["opening"] + 121
    return TenderLot(id=f"{n}.{lot_index}" if lot_index else str(n), n=n, lot_index=lot_index,
                     status=status, j120=d(j120) if j120 is not None else None, **dates)
