"""Phase « contract » (#68): a new reference, a positive duration, a daily rate as proc_rules reads it."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_execution import service
from modules.proc_execution.contract import PhaseRejected, SignedContract
from modules.proc_execution.tests.phase_helpers import NEW_REF, REF, day, known_lots, record, store, trail  # noqa: F401


def signed(**over) -> SignedContract:
    data = dict(contract_ref=NEW_REF, signed_on=day(-1), amount_excl_vat=Decimal("1000"), duration_days=30,
                daily_rate="1/1000")
    return SignedContract(**(data | over))


def test_duration_days_boundary(store):
    assert record(signed(duration_days=1), store).duration_days == 1
    with pytest.raises(ValidationError):
        signed(duration_days=0)


@pytest.mark.parametrize("rate", ["0/1000", "1/0", "abc", "1/1000/2", "-1/1000", "1/", ""])
def test_daily_rate_boundary_rejected(rate):
    with pytest.raises(ValidationError):
        signed(daily_rate=rate)


def test_daily_rate_boundary_accepted(store):
    assert record(signed(daily_rate="1/1000"), store).daily_rate == "1/1000"
    assert record(signed(contract_ref="NEW-2", daily_rate="1/1"), store).daily_rate == "1/1"


def test_amount_boundary():
    assert signed(amount_excl_vat=Decimal("0.001")).amount_excl_vat == Decimal("0.001")
    for bad in (Decimal("0"), Decimal("-1"), Decimal("0.0001")):
        with pytest.raises(ValidationError):
            signed(amount_excl_vat=bad)


def test_ref_already_present_boundary(store):
    with pytest.raises(PhaseRejected, match="existe déjà"):
        record(signed(contract_ref=REF), store)                        # a sample contract of the YAML file
    record(signed(), store)
    with pytest.raises(PhaseRejected, match="existe déjà"):
        record(signed(), store)                                        # an earlier record
    assert len(service.phase_history("contract", NEW_REF, store=store)) == 1


def test_lot_id_boundary(store):
    assert record(signed(lot_id="11"), store).lot_id == "11"
    assert record(signed(contract_ref="NEW-2", lot_id="12.1"), store).lot_id == "12.1"
    assert record(signed(contract_ref="NEW-3", lot_id=None), store).lot_id is None
    with pytest.raises(PhaseRejected, match="Lot inconnu : 12.2"):
        record(signed(contract_ref="NEW-4", lot_id="12.2"), store)      # tender 12 exists, its lot 2 does not
    with pytest.raises(PhaseRejected, match="Lot inconnu : 99"):
        record(signed(contract_ref="NEW-5", lot_id="99"), store)
    for bad in ("11.", ".1", "11.2.3", "abc", " 11"):
        with pytest.raises(ValidationError):
            signed(lot_id=bad)


def test_signed_on_boundary(store):
    assert record(signed(signed_on=day(0)), store).signed_on == day(0)
