"""Offers received on a lot (#68): confirmed by a person, never after the opening, confidential."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_contracts import service
from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.contract import Bid, PhaseRejected, ReadOnlyStore
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.phase_helpers import OPENING_OFFSET, bid, day, lots, repo, trail  # noqa: F401


def record(repo, **over):
    return service.record_bid(bid(**over), AS_OF, repo)


def test_bid_requires_confirmation(repo):
    with pytest.raises(PhaseRejected, match="BF18"):
        record(repo, confirmed=False)
    assert repo.list_bids("1") == []                                  # nothing written


@pytest.mark.parametrize("who", ["", "   "])
def test_bid_requires_recorder(repo, who):
    with pytest.raises(PhaseRejected, match="recorded_by"):
        record(repo, recorded_by=who)
    assert repo.list_bids("1") == []


def test_bid_on_as_of_accepted_next_day_rejected(repo):
    repo.lots["1"] = repo.lots["1"].model_copy(update={"opening": service._midnight(day(3))})   # opening is later
    assert record(repo, received_on=AS_OF).received_on == AS_OF
    with pytest.raises(PhaseRejected, match="futur"):
        record(repo, received_on=day(1))
    assert len(repo.list_bids("1")) == 1


def test_bid_unknown_lot_rejected(repo):
    with pytest.raises(PhaseRejected, match="lot inconnu"):
        record(repo, lot_id="99")


def test_bid_on_opening_day_accepted_day_after_rejected(repo):
    assert record(repo, received_on=day(OPENING_OFFSET)).id == 1
    with pytest.raises(PhaseRejected, match="après l'ouverture"):
        record(repo, bidder_ref="OFF-002", received_on=day(OPENING_OFFSET + 1))
    assert [b.bidder_ref for b in repo.list_bids("1")] == ["OFF-001"]


def test_bid_on_a_lot_without_opening_date_rejected(repo):
    with pytest.raises(PhaseRejected, match="ouverture"):
        record(repo, lot_id="3", received_on=day(-30))


def test_bid_amount_boundaries(repo):
    assert record(repo, amount_tnd=Decimal("0.001")).amount_tnd == Decimal("0.001")
    assert record(repo, bidder_ref="OFF-002", amount_tnd=None).amount_tnd is None
    for bad in (Decimal("0"), Decimal("-1"), Decimal("0.0001")):       # 0, negative, finer than the millime
        with pytest.raises(ValidationError):
            bid(amount_tnd=bad)


def test_bidder_ref_length_and_charset(repo):
    assert record(repo, bidder_ref="A" * 32).bidder_ref == "A" * 32
    assert record(repo, bidder_ref="a.b_c-9").bidder_ref == "a.b_c-9"
    for bad in ("A" * 33, "", "Société X", "OFF 1", "OFF-1\n"):
        with pytest.raises(ValidationError):
            bid(bidder_ref=bad)


def test_note_boundary(repo):
    assert record(repo, note="x" * 2000).note == "x" * 2000
    with pytest.raises(ValidationError):
        bid(note="x" * 2001)


def test_bid_is_always_confidential(repo):
    assert record(repo).confidential is True
    stored = repo.list_bids("1")[0]
    with pytest.raises(ValidationError):
        Bid(**(stored.model_dump() | {"confidential": False}))


def test_bids_listed_by_lot_oldest_first(repo):
    record(repo, lot_id="1", bidder_ref="OFF-001")
    record(repo, lot_id="2.1", bidder_ref="OFF-009")
    record(repo, lot_id="1", bidder_ref="OFF-002")
    assert [b.bidder_ref for b in service.list_bids("1", repo)] == ["OFF-001", "OFF-002"]
    assert [b.bidder_ref for b in service.list_bids("2.1", repo)] == ["OFF-009"]
    assert service.list_bids("2.2", repo) == []


def test_bids_survive_reimport(repo):
    record(repo, amount_tnd=Decimal("125000.500"))
    report = service.replace_all(lots(), [], repo, AS_OF)            # the file is imported again
    assert report.tender_lots == 4
    assert [(b.bidder_ref, b.amount_tnd) for b in repo.list_bids("1")] == [("OFF-001", Decimal("125000.500"))]


def test_json_store_is_read_only_for_bids():
    json_repo = JsonRepository()
    target = next(t for t in json_repo.list_lots() if t.opening is not None)
    received = min(target.opening.date(), AS_OF)
    with pytest.raises(ReadOnlyStore):
        service.record_bid(bid(lot_id=target.id, received_on=received), AS_OF, json_repo)
    assert json_repo.list_bids(target.id) == []


def test_bid_audit_entry_carries_no_offer_data(repo, trail):  # noqa: F811
    record(repo, amount_tnd=Decimal("98765.432"), note="pli reçu en main propre")
    [event] = trail
    assert (event.action, event.actor, event.target) == ("proc_contracts.bid_recorded", "u1", "lot:1")
    assert event.human_confirmed and event.validation.by == "u1"
    dumped = event.model_dump_json()
    for secret in ("OFF-001", "98765", "pli reçu"):
        assert secret not in dumped
    assert event.details == {"bid_id": 1, "received_on": day(OPENING_OFFSET).isoformat(), "has_note": True}
