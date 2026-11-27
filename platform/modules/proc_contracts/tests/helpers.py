from datetime import date, datetime, timedelta

from modules.proc_contracts.contract import TenderLot

AS_OF = date(2026, 11, 27)


def d(offset: int) -> datetime:
    return datetime.combine(AS_OF + timedelta(days=offset), datetime.min.time())


def lot(n: int, status: str, lot_index: int | None = None, **steps) -> TenderLot:
    """Lot with step dates as day offsets from AS_OF (other fields passed through)."""
    dates = {k: d(v) for k, v in steps.items() if isinstance(v, int) and not isinstance(v, bool)}
    other = {k: v for k, v in steps.items() if k not in dates}
    if "opening" in dates:
        o = steps["opening"]
        dates |= {"j60": d(o + 61), "j120_minus_45": d(o + 76), "j90": d(o + 91), "j120": d(o + 121)}
    return TenderLot(id=f"{n}.{lot_index}" if lot_index else str(n), n=n, lot_index=lot_index,
                     status=status, **dates, **other)
