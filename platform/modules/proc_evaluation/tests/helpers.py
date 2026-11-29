"""Builders for fictitious lots and entries. Bidders are fictitious and amounts are round."""
from datetime import date, datetime
from decimal import Decimal

from modules.proc_contracts.contract import BidReceived, CommitteeSessionEntry, RecordedEntry, TenderLot
from modules.proc_evaluation.models import ScreeningParams

OPENING = date(2026, 3, 10)


def lot(opening: date | None = OPENING, j120: date | None = date(2026, 7, 9)) -> TenderLot:
    return TenderLot(id="11", n=11, lot="Lot fictif", status="under_evaluation",
                     opening=datetime.combine(opening, datetime.min.time()) if opening else None,
                     j120=datetime.combine(j120, datetime.min.time()) if j120 else None,
                     awardee="Attributaire fictif", amount_tnd=1.0)


def screening(status="to_confirm", article=None, version=None, min_offers=3) -> ScreeningParams:
    return ScreeningParams(rule_id="evaluation_screening", low_ratio=Decimal("0.80"), high_ratio=Decimal("1.20"),
                           min_offers=min_offers, kind="recommendation", status=status, article=article,
                           version=version, flags=[] if status == "active" else ["to_confirm"])


def bid(id_: int, bidder: str, amount: str, on: date = OPENING, label="recorded", superseded_by=None,
        flags: list[str] | None = None, corrects: int | None = None) -> RecordedEntry:
    entry = BidReceived(lot_id="11", on=on, recorded_by="agent-test", confirmed=True, bidder=bidder,
                        amount_excl_vat=Decimal(amount), label=label, correction=corrects is not None,
                        corrects=corrects, note="correction" if corrects else None)
    return RecordedEntry(id=id_, entry=entry, n=11, lot_label="Lot fictif", phase="bids", trigger=None,
                         recorded_at=datetime(2026, 3, 11), superseded_by=superseded_by, flags=flags or [])


def session(id_: int, on: date, body="evaluation", label="recorded") -> RecordedEntry:
    entry = CommitteeSessionEntry(lot_id="11", on=on, recorded_by="agent-test", confirmed=True, body=body,
                                  label=label)
    return RecordedEntry(id=id_, entry=entry, n=11, lot_label="Lot fictif", phase="committee_sessions",
                         trigger=None, recorded_at=datetime(2026, 3, 11))


def three(a: str, b: str, c: str) -> list[RecordedEntry]:
    return [bid(1, "Soumissionnaire A", a), bid(2, "Soumissionnaire B", b), bid(3, "Soumissionnaire C", c)]
