"""Phase « amendments » (#68): it changes the amount or the duration, and cannot predate the contract's signature.
No legal percentage cap is applied: that threshold is not in rules_draft.yaml."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_execution.contract import Amendment, PhaseRejected, SignedContract
from modules.proc_execution.tests.phase_helpers import NEW_REF, REF, day, known_lots, record, store, trail  # noqa: F401


def amendment(ref=REF, on=-5, amount="0", days=0, **over) -> Amendment:
    return Amendment(contract_ref=ref, signed_on=day(on), amount_delta=Decimal(amount), days_delta=days, **over)


def test_one_delta_is_enough_boundary(store):
    assert record(amendment(amount="0", days=1), store).days_delta == 1
    assert record(amendment(amount="0.001", days=0), store).amount_delta == Decimal("0.001")
    assert record(amendment(amount="-0.001", days=0), store).amount_delta == Decimal("-0.001")
    assert record(amendment(amount="0", days=-1), store).days_delta == -1


def test_both_deltas_zero_rejected_boundary(store):
    with pytest.raises(PhaseRejected, match="nuls"):
        record(amendment(amount="0", days=0), store)
    assert store.history("amendments", REF) == []


def test_not_before_the_contract_signature_boundary(store):
    record(SignedContract(contract_ref=NEW_REF, signed_on=day(-30), amount_excl_vat=Decimal("1000"),
                          duration_days=30, daily_rate="1/1000"), store)
    assert record(amendment(ref=NEW_REF, on=-30, days=1), store).signed_on == day(-30)   # the signature day itself
    with pytest.raises(PhaseRejected, match="précède la signature"):
        record(amendment(ref=NEW_REF, on=-31, days=1), store)


def test_sample_contract_has_no_signature_date_to_compare(store):
    assert record(amendment(on=-400, days=1), store).signed_on == day(-400)


def test_no_legal_cap_is_applied(store):
    """The cap on amendments is not in rules_draft.yaml and must not be invented: a huge one is accepted."""
    assert record(amendment(amount="99999999999.999"), store).amount_delta == Decimal("99999999999.999")
    with pytest.raises(ValidationError):
        amendment(amount="100000000000.000")                                  # only what Numeric(14, 3) can hold
