"""An unsuccessful lot has no execution (R5, #56), but its bids and sessions stay recordable."""
import pytest

from modules.proc_contracts.contract import EntryRejected
from modules.proc_contracts.tests.record_helpers import (
    acceptance, amendment, bid, guarantee, order, record, repo_with, session, signed_lot, statement,
)


@pytest.fixture
def repo():
    return repo_with(signed_lot(status="unsuccessful", signature_date=None, board_date=None))


def test_bid_on_unsuccessful_lot_accepted(repo):
    assert record(repo, bid()).id == 1
    assert record(repo, session(body="evaluation")).id == 2
    assert record(repo, guarantee(on=-201, guarantee="bid")).id == 3


def test_start_order_on_unsuccessful_lot_rejected(repo):
    for entry in (order(), statement(), amendment(), acceptance(), guarantee(), guarantee(guarantee="retention")):
        with pytest.raises(EntryRejected, match="infructueux"):
            record(repo, entry)
    assert repo.entries == []
