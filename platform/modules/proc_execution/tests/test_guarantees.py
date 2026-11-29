"""Phase « guarantees » (#68): an issue row, then a release row for a kind that was issued."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_execution.contract import Guarantee, PhaseRejected
from modules.proc_execution.tests.phase_helpers import REF, day, known_lots, record, store, trail  # noqa: F401


def guarantee(kind="definitive", issued=-20, released=None, amount="1000") -> Guarantee:
    return Guarantee(contract_ref=REF, kind=kind, amount=Decimal(amount), issued_on=day(issued),
                     released_on=None if released is None else day(released))


def test_released_on_issued_on_accepted_boundary(store):
    record(guarantee(issued=-20), store)
    saved = record(guarantee(issued=-20, released=-20), store)          # released the day it was issued
    assert saved.released_on == day(-20)


def test_released_a_day_before_issued_rejected_boundary(store):
    record(guarantee(issued=-20), store)
    with pytest.raises(PhaseRejected, match="mainlevée.*précède l'émission"):
        record(guarantee(issued=-20, released=-21), store)
    assert len(store.history("guarantees", REF)) == 1


def test_release_of_a_kind_never_issued_rejected_boundary(store):
    record(guarantee(kind="definitive", issued=-20), store)
    with pytest.raises(PhaseRejected, match="Aucune garantie de ce type"):
        record(guarantee(kind="retention", issued=-20, released=-10), store)
    assert record(guarantee(kind="definitive", issued=-20, released=-10), store).released_on == day(-10)


def test_release_with_nothing_issued_at_all_rejected(store):
    with pytest.raises(PhaseRejected, match="rien à libérer"):
        record(guarantee(issued=-20, released=-10), store)


def test_every_kind_can_be_issued(store):
    for kind in ("provisional", "definitive", "retention", "advance"):
        assert record(guarantee(kind=kind), store).kind == kind


def test_amount_boundary():
    assert guarantee(amount="0.001").amount == Decimal("0.001")
    for bad in ("0", "-1"):
        with pytest.raises(ValidationError):
            guarantee(amount=bad)
