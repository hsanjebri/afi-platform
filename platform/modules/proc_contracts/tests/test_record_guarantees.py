"""A guarantee release is recorded after the fact and must point at a live guarantee (R12, #56)."""
import pytest

from modules.proc_contracts import service
from modules.proc_contracts.contract import EntryRejected
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.proc_contracts.tests.record_helpers import (
    LOT, bid, guarantee, record, release, repo_with, signed_lot,
)


@pytest.fixture
def repo():
    return repo_with(signed_lot(), lot(12, "signed", opening=-100, signature_date=-50))


def test_release_of_unknown_entry_rejected(repo):
    with pytest.raises(EntryRejected, match="caution enregistrée"):
        record(repo, release(99))
    assert repo.entries == []


def test_release_of_a_bid_rejected(repo):
    offer = record(repo, bid())
    with pytest.raises(EntryRejected, match="caution enregistrée"):
        record(repo, release(offer.id))


def test_release_of_another_lots_guarantee_rejected(repo):
    other = record(repo, guarantee(lot_id="12", on=-45))
    with pytest.raises(EntryRejected, match="caution enregistrée"):
        record(repo, release(other.id))


def test_second_release_rejected(repo):
    held = record(repo, guarantee())
    record(repo, release(held.id))
    with pytest.raises(EntryRejected, match="déjà une mainlevée"):
        record(repo, release(held.id, on=-9))


def test_release_can_itself_be_corrected_then_guarantee_is_live_again(repo):
    held = record(repo, guarantee())
    first = record(repo, release(held.id, on=-10))
    record(repo, release(held.id, on=-8, correction=True, corrects=first.id, note="date de la main levée"))
    assert service.contract_record(LOT, AS_OF, repo).outstanding_guarantees == 0
