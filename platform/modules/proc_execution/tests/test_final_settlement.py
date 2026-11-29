"""Phase « final_settlement » (#68), the end point: after the final acceptance, once, penalties never negative."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_execution import service
from modules.proc_execution.contract import Acceptance, FinalSettlement, PhaseRejected
from modules.proc_execution.tests.phase_helpers import REF, day, known_lots, record, store, trail  # noqa: F401


def settlement(offset=-1, balance="0", withheld="0") -> FinalSettlement:
    return FinalSettlement(contract_ref=REF, settled_on=day(offset), balance_excl_vat=Decimal(balance),
                           penalties_withheld=Decimal(withheld))


@pytest.fixture
def accepted(store):
    record(Acceptance(contract_ref=REF, kind="provisional", on=day(-20)), store)
    record(Acceptance(contract_ref=REF, kind="final", on=day(-10)), store)
    return store


def test_settled_on_the_final_acceptance_day_accepted_boundary(accepted):
    assert record(settlement(-10), accepted).settled_on == day(-10)


def test_settled_a_day_before_the_final_acceptance_rejected_boundary(accepted):
    with pytest.raises(PhaseRejected, match="précède la réception définitive"):
        record(settlement(-11), accepted)
    assert accepted.history("final_settlement", REF) == []


def test_no_final_acceptance_rejected_boundary(store):
    with pytest.raises(PhaseRejected, match="suppose une réception définitive"):
        record(settlement(-1), store)
    record(Acceptance(contract_ref=REF, kind="provisional", on=day(-20)), store)
    with pytest.raises(PhaseRejected, match="suppose une réception définitive"):
        record(settlement(-1), store)                                   # a provisional acceptance is not enough


def test_a_second_settlement_rejected_boundary(accepted):
    record(settlement(-5), accepted)
    with pytest.raises(PhaseRejected, match="déjà enregistré"):
        record(settlement(-4), accepted)
    assert len(service.phase_history("final_settlement", REF, store=accepted)) == 1


def test_negative_balance_allowed_boundary(accepted):
    assert record(settlement(balance="-0.001"), accepted).balance_excl_vat == Decimal("-0.001")


def test_penalties_withheld_boundary(accepted):
    for bad in ("-0.001", "-1"):
        with pytest.raises(ValidationError):
            settlement(withheld=bad)
    assert record(settlement(withheld="0"), accepted).penalties_withheld == Decimal("0")
