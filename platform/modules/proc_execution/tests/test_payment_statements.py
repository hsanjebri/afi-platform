"""Phase « payment_statements » (#68): paid after submitted, never above the contract amount plus its amendments."""
from decimal import Decimal

import pytest

from modules.proc_execution.contract import Amendment, PaymentStatement, PhaseRejected, SignedContract
from modules.proc_execution.tests.phase_helpers import (  # noqa: F401
    NEW_REF, REF, SAMPLE_AMOUNT, day, known_lots, record, store, trail,
)


def statement(amount, kind="interim", ref=REF, submitted=-10, paid=None) -> PaymentStatement:
    return PaymentStatement(contract_ref=ref, kind=kind, amount_excl_vat=Decimal(amount), submitted_on=day(submitted),
                            paid_on=None if paid is None else day(paid))


def test_paid_on_not_before_submitted_boundary(store):
    assert record(statement("10", submitted=-5, paid=-5), store).paid_on == day(-5)
    with pytest.raises(PhaseRejected, match="précède le décompte"):
        record(statement("10", submitted=-5, paid=-6), store)
    assert record(statement("10", submitted=-5, paid=None), store).paid_on is None      # not paid yet


def test_total_may_equal_the_contract_amount_boundary(store):
    record(statement("1000000"), store)
    assert record(statement("200000"), store).amount_excl_vat == Decimal("200000")      # Σ == 1 200 000 exactly


def test_total_above_the_contract_amount_by_a_millime_rejected(store):
    record(statement("1000000"), store)
    with pytest.raises(PhaseRejected, match="interne") as err:
        record(statement("200000.001"), store)
    message = "".join(" " if ch.isspace() else ch for ch in str(err.value))           # _fmt groups with a fine space
    assert "1 200 000,001 TND" in message and "1 200 000,000 TND" in message
    assert len(store.history("payment_statements", REF)) == 1


def test_amendments_raise_and_lower_the_ceiling_boundary(store):
    record(Amendment(contract_ref=REF, signed_on=day(-20), amount_delta=Decimal("50000.500")), store)
    record(Amendment(contract_ref=REF, signed_on=day(-19), amount_delta=Decimal("-0.500")), store)
    ceiling = SAMPLE_AMOUNT + Decimal("50000")
    record(statement(str(ceiling)), store)                                               # exactly the ceiling
    with pytest.raises(PhaseRejected, match="interne"):
        record(statement("0.001"), store)


def test_ceiling_of_a_recorded_contract_is_its_own_amount(store):
    record(SignedContract(contract_ref=NEW_REF, signed_on=day(-30), amount_excl_vat=Decimal("500.500"),
                          duration_days=10, daily_rate="1/1000"), store)
    record(statement("500.500", ref=NEW_REF), store)
    with pytest.raises(PhaseRejected, match="interne"):
        record(statement("0.001", ref=NEW_REF), store)


def test_second_final_statement_rejected_boundary(store):
    record(statement("100", kind="final"), store)
    with pytest.raises(PhaseRejected, match="décompte final est déjà"):
        record(statement("100", kind="final"), store)
    assert record(statement("100", kind="interim"), store).kind == "interim"


def test_statements_of_another_contract_do_not_count(store):
    record(statement(str(SAMPLE_AMOUNT)), store)
    assert record(statement("1", ref="S-02"), store).contract_ref == "S-02"
