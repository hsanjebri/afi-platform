"""Amounts of the contract record (#56): Decimal to the millime, thresholds at the exact boundary."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_contracts import service
from modules.proc_contracts.contract import EntryRejected
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.record_helpers import (
    LOT, amendment, bid, guarantee, record, release, repo_with, signed_lot, statement,
)


def rec_of(repo):
    return service.contract_record(LOT, AS_OF, repo)


def test_zero_amount_rejected():
    for build in (lambda: bid(amount="0"), lambda: statement(amount="0"), lambda: guarantee(amount="0")):
        with pytest.raises(ValidationError, match="greater than 0"):
            build()


def test_one_millime_accepted():
    repo = repo_with(signed_lot())
    assert record(repo, statement(amount="0.001")).entry.amount_excl_vat == Decimal("0.001")
    assert rec_of(repo).total_paid == Decimal("0.001")


def test_negative_amount_rejected():
    with pytest.raises(ValidationError):
        statement(amount="-1")
    with pytest.raises(ValidationError):
        bid(amount="-0.001")


def test_paid_equal_to_contract_plus_amendments_not_flagged():
    repo = repo_with(signed_lot())                                   # 100000.000
    record(repo, amendment(amount_delta="5000.500"))
    record(repo, statement(statement="final", number=1, amount="105000.500"))
    rec = rec_of(repo)
    assert (rec.current_amount, rec.total_paid) == (Decimal("105000.500"), Decimal("105000.500"))
    assert "paid_exceeds_contract" not in rec.flags


def test_paid_one_millime_above_flagged():
    repo = repo_with(signed_lot())
    record(repo, amendment(amount_delta="5000.500"))
    record(repo, statement(statement="final", number=1, amount="105000.501"))
    rec = rec_of(repo)
    assert rec.total_paid - rec.current_amount == Decimal("0.001")
    assert rec.flags == ["paid_exceeds_contract"]


def test_amendment_down_to_zero_rejected():
    repo = repo_with(signed_lot())
    with pytest.raises(EntryRejected, match="zéro"):
        record(repo, amendment(amount_delta="-100000.000"))
    assert repo.entries == []


def test_amendment_down_to_one_millime_accepted():
    repo = repo_with(signed_lot())
    record(repo, amendment(amount_delta="-99999.999"))
    assert rec_of(repo).current_amount == Decimal("0.001")


def test_amendments_add_up_before_the_floor_check():
    repo = repo_with(signed_lot())
    record(repo, amendment(number=1, amount_delta="-60000.000"))
    with pytest.raises(EntryRejected, match="zéro"):
        record(repo, amendment(number=2, amount_delta="-40000.000"))       # 100000 - 60000 - 40000 = 0
    assert record(repo, amendment(number=2, amount_delta="-39999.999")).id == 2


def test_float_amount_converted_without_binary_noise():
    repo = repo_with(signed_lot(amount_tnd=0.1))
    rec = rec_of(repo)
    assert rec.original_amount == Decimal("0.100") and str(rec.original_amount) == "0.100"
    assert str(rec_of(repo_with(signed_lot(amount_tnd=1234.567))).original_amount) == "1234.567"


def test_lot_amount_rounds_half_up_to_the_millime():
    assert rec_of(repo_with(signed_lot(amount_tnd=1.0005))).original_amount == Decimal("1.001")
    assert rec_of(repo_with(signed_lot(amount_tnd=1.0004))).original_amount == Decimal("1.000")


def test_unknown_contract_amount_skips_the_check_and_flags():
    repo = repo_with(signed_lot(amount_tnd=None))
    record(repo, amendment(amount_delta="-1000000.000"))                    # no floor without an amount
    record(repo, statement(amount="999999.999"))
    rec = rec_of(repo)
    assert (rec.original_amount, rec.current_amount) == (None, None)
    assert rec.flags == ["contract_amount_unknown"]
    assert rec.total_paid == Decimal("999999.999")


def test_unknown_amount_is_flagged_before_any_amount_check_applies():
    assert "contract_amount_unknown" in rec_of(repo_with(signed_lot(amount_tnd=None))).flags


def test_outstanding_guarantees_excludes_released():
    repo = repo_with(signed_lot())
    held = record(repo, guarantee(amount="3000.000"))
    record(repo, guarantee(guarantee="retention", amount="1500.500"))
    assert rec_of(repo).outstanding_guarantees == Decimal("4500.500")
    record(repo, release(held.id))
    assert rec_of(repo).outstanding_guarantees == Decimal("1500.500")


def test_current_days_adds_amendment_days():
    repo = repo_with(signed_lot())                                          # 180 days
    record(repo, amendment(number=1, amount_delta="0", days_delta=30))
    record(repo, amendment(number=2, amount_delta="0", days_delta=-10))
    assert rec_of(repo).current_days == 200
    assert rec_of(repo_with(signed_lot(contract_days=None))).current_days is None
