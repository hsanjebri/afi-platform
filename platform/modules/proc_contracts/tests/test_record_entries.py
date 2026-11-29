"""Rules R1 to R4, R7, R8, R10 and R14 of the contract record (#56): what makes an entry refused."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_contracts import service
from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.contract import EntryRejected, ReadOnlyStore
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.record_helpers import amendment, bid, record, repo_with, signed_lot


@pytest.fixture
def repo():
    return repo_with(signed_lot())


def test_unconfirmed_entry_is_rejected(repo):
    with pytest.raises(EntryRejected, match="BF18"):
        record(repo, bid(confirmed=False))
    assert repo.entries == []
    assert record(repo, bid(confirmed=True)).id == 1                      # the boundary: True is accepted


def test_blank_recorded_by_is_rejected(repo):
    with pytest.raises(EntryRejected, match="recorded_by"):
        record(repo, bid(recorded_by="  "))
    assert repo.entries == []
    assert record(repo, bid(recorded_by=" Marie ")).entry.recorded_by == "Marie"   # trimmed when kept


def test_entry_dated_today_is_accepted(repo):
    assert record(repo, bid(on=0)).entry.on == AS_OF


def test_entry_dated_tomorrow_is_rejected(repo):
    with pytest.raises(EntryRejected, match="date future"):
        record(repo, bid(on=1))
    assert repo.entries == []


def test_unknown_lot_is_rejected(repo):
    with pytest.raises(EntryRejected, match="lot inconnu : 999"):
        record(repo, bid(lot_id="999"))
    assert repo.entries == []


def test_corrects_without_correction_flag_is_rejected(repo):
    first = record(repo, bid())
    with pytest.raises(EntryRejected, match="correction=true"):
        record(repo, bid(corrects=first.id, note="vu"))
    assert len(repo.entries) == 1


def test_note_of_500_chars_accepted_501_rejected(repo):
    assert record(repo, bid(note="x" * 500)).entry.note == "x" * 500
    with pytest.raises(EntryRejected, match="500"):
        record(repo, bid(note="x" * 501))
    assert len(repo.entries) == 1


def test_empty_amendment_is_rejected(repo):
    with pytest.raises(EntryRejected, match="avenant"):
        record(repo, amendment(amount_delta="0", days_delta=0))
    assert repo.entries == []
    assert record(repo, amendment(number=1, amount_delta="0", days_delta=1)).id == 1          # days only
    assert record(repo, amendment(number=2, amount_delta="-0.001", days_delta=0)).id == 2     # amount only


def test_amount_with_four_decimals_is_rejected():
    with pytest.raises(ValidationError, match="3 decimal"):
        bid(amount="1.0005")
    assert bid(amount="1.001").amount_excl_vat == Decimal("1.001")


def test_json_store_is_read_only():
    store = JsonRepository()
    some_lot = store.list_lots()[0]
    with pytest.raises(ReadOnlyStore):
        service.record_entry(bid(lot_id=some_lot.id), AS_OF, store)
    assert store.list_entries() == []
