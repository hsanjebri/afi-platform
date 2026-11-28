"""Shared fixtures for the contract record tests (#56). Synthetic lots and amounts only."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from modules.proc_contracts import service
from modules.proc_contracts.adapters.memory import InMemoryRepository
from modules.proc_contracts.contract import (
    Acceptance, Amendment, BidReceived, CommitteeSessionEntry, GuaranteeLodged, GuaranteeReleased, PaymentStatement,
    PlanItem, PlanLinkDecision, ServiceOrder, TenderLot,
)
from modules.proc_contracts.tests.helpers import AS_OF, lot

LOT = "11"
OBJECT = "أشغال تهيئة المنطقة الصناعية النخيل 03 من ولاية الواحة"


def day(k: int) -> date:
    return AS_OF + timedelta(days=k)


_PLAIN = ("amount_tnd", "contract_days", "lot", "object", "kind")   # `lot()` reads every int as a day offset


def signed_lot(**overrides) -> TenderLot:
    """Tender 11, one lot: opened 200 days ago, signed 100 days ago, 100000.000 TND, 180 days."""
    fields = dict(opening=-200, commission_submission=-160, board_date=-150, signature_date=-100,
                  amount_tnd=100000.0, contract_days=180, lot="Lot 1", object=OBJECT, kind="works") | overrides
    status = fields.pop("status", "signed")
    plain = {k: fields.pop(k) for k in _PLAIN if k in fields}
    return lot(11, status, **fields).model_copy(update=plain)


def repo_with(*lots: TenderLot, plan_link: int | None = None) -> InMemoryRepository:
    """An in-memory store; `plan_link` confirms that plan line for tender 11 (a person's decision)."""
    repo = InMemoryRepository(lots, plan=[PlanItem(id="tender-3", n=3, kind="tender", object=OBJECT)])
    if plan_link is not None:
        repo.add_plan_link(PlanLinkDecision(n=11, plan_n=plan_link, decided_by="agent-test",
                                            decided_at=datetime(2026, 1, 5, tzinfo=UTC)))
    return repo


def _e(cls, on: int, **kw):
    base = dict(lot_id=LOT, on=day(on), recorded_by="agent-test", confirmed=True)
    return cls(**(base | kw))


def bid(on=-201, bidder="Soumissionnaire A", amount="90000.000", **kw):
    return _e(BidReceived, on, bidder=bidder, amount_excl_vat=Decimal(amount), **kw)


def session(on=-165, body="markets_commission", **kw):
    return _e(CommitteeSessionEntry, on, body=body, **kw)


def order(on=-90, order="start", **kw):
    return _e(ServiceOrder, on, order=order, **kw)


def statement(on=-60, statement="interim", number=1, amount="60000.000", **kw):
    return _e(PaymentStatement, on, statement=statement, number=number, amount_excl_vat=Decimal(amount), **kw)


def amendment(on=-50, number=1, amount_delta="5000.500", days_delta=30, **kw):
    return _e(Amendment, on, number=number, amount_delta=Decimal(amount_delta), days_delta=days_delta, **kw)


def acceptance(on=-20, acceptance="provisional", **kw):
    return _e(Acceptance, on, acceptance=acceptance, **kw)


def guarantee(on=-95, guarantee="performance", amount="3000.000", **kw):
    return _e(GuaranteeLodged, on, guarantee=guarantee, amount=Decimal(amount), **kw)


def release(of_entry: int, on=-10, **kw):
    return _e(GuaranteeReleased, on, of_entry=of_entry, **kw)


def record(repo, entry, as_of: date = AS_OF):
    return service.record_entry(entry, as_of, repo)


def fill_settled(repo):
    """The 13 entries of one contract, from the first offer to the final settlement (synthetic)."""
    record(repo, bid(bidder="Entreprise A", amount="95000.000"))
    record(repo, bid(bidder="Entreprise B", amount="100000.000"))
    record(repo, session(on=-200, body="opening"))
    record(repo, session(on=-165, body="markets_commission", opinion="favourable"))
    held = record(repo, guarantee(on=-95, guarantee="performance", amount="3000.000"))
    record(repo, order(on=-90))
    record(repo, statement(on=-89, statement="advance", number=1, amount="10000.000"))
    record(repo, amendment(on=-50, number=1, amount_delta="5000.500", days_delta=30))
    record(repo, statement(on=-60, statement="interim", number=2, amount="60000.000"))
    record(repo, acceptance(on=-20, acceptance="provisional"))
    record(repo, statement(on=-15, statement="final", number=3, amount="35000.500"))
    record(repo, acceptance(on=-10, acceptance="final"))
    record(repo, release(held.id, on=-10))


def settled_repo():
    repo = repo_with(signed_lot(), plan_link=3)
    fill_settled(repo)
    return repo
