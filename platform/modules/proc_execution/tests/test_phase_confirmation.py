"""What every phase shares (#68): a named person confirms (BF18), nothing dated in the future, a known contract."""
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_execution import service
from modules.proc_execution.contract import (
    POST_AWARD_PHASES, Acceptance, Amendment, ContractNotFound, FinalSettlement, Guarantee, PaymentStatement,
    PhaseRejected, ServiceOrder, SignedContract,
)
from modules.proc_execution.tests.phase_helpers import (  # noqa: F401
    AS_OF, NEW_REF, REF, day, known_lots, record, store, trail,
)


def one_per_phase(offset: int, ref: str = REF) -> dict:
    """A record of each phase whose every date is `day(offset)` (valid on its own, whatever the history)."""
    on = day(offset)
    return {
        "contract": SignedContract(contract_ref=NEW_REF, signed_on=on, amount_excl_vat=Decimal("1000"),
                                   duration_days=30, daily_rate="1/1000"),
        "service_orders": ServiceOrder(contract_ref=ref, kind="start", issued_on=on),
        "payment_statements": PaymentStatement(contract_ref=ref, kind="advance", amount_excl_vat=Decimal("10"),
                                               submitted_on=on, paid_on=on),
        "amendments": Amendment(contract_ref=ref, signed_on=on, days_delta=1),
        "acceptances": Acceptance(contract_ref=ref, kind="provisional", on=on),
        "guarantees": Guarantee(contract_ref=ref, kind="definitive", amount=Decimal("10"), issued_on=on),
        "final_settlement": FinalSettlement(contract_ref=ref, settled_on=on, balance_excl_vat=Decimal("0")),
    }


@pytest.mark.parametrize("phase", POST_AWARD_PHASES)
def test_unconfirmed_record_rejected(phase, store, trail):
    with pytest.raises(PhaseRejected, match="confirmed"):
        record(one_per_phase(0)[phase], store, confirmed=False)
    assert all(store.history(p, r) == [] for p in POST_AWARD_PHASES for r in (REF, NEW_REF)) and trail == []


@pytest.mark.parametrize("phase", POST_AWARD_PHASES)
def test_future_date_rejected(phase, store):
    with pytest.raises(PhaseRejected, match="futur"):
        record(one_per_phase(1)[phase], store)                           # as_of + 1 day
    assert store.history(phase, REF) == [] and store.history(phase, NEW_REF) == []


def test_date_on_as_of_is_not_in_the_future(store):
    assert record(one_per_phase(0)["service_orders"], store).issued_on == AS_OF


def test_payment_and_release_dates_are_checked_too(store):
    record(Guarantee(contract_ref=REF, kind="advance", amount=Decimal("5"), issued_on=day(-9)), store)
    with pytest.raises(PhaseRejected, match="paiement.*futur"):
        record(PaymentStatement(contract_ref=REF, kind="interim", amount_excl_vat=Decimal("5"),
                                submitted_on=day(0), paid_on=day(1)), store)
    with pytest.raises(PhaseRejected, match="mainlevée.*futur"):
        record(Guarantee(contract_ref=REF, kind="advance", amount=Decimal("5"), issued_on=day(-9),
                         released_on=day(1)), store)


@pytest.mark.parametrize("who", ["", "  "])
def test_a_named_person_is_required(who, store):
    with pytest.raises(PhaseRejected, match="personne nommée"):
        record(one_per_phase(0)["service_orders"], store, user_id=who)


def test_unknown_contract_rejected(store):
    for phase, rec in one_per_phase(0, ref="NOPE").items():
        if phase != "contract":                                         # a signed contract introduces its ref
            with pytest.raises(ContractNotFound):
                record(rec, store)
    with pytest.raises(ContractNotFound):
        service.phase_history("service_orders", "NOPE", store=store)


def test_note_boundary(store):
    ok = ServiceOrder(contract_ref=REF, kind="start", issued_on=day(0), note="x" * 2000)
    assert record(ok, store).note == "x" * 2000
    with pytest.raises(ValidationError):
        ServiceOrder(contract_ref=REF, kind="start", issued_on=day(0), note="x" * 2001)


def test_record_is_stamped_and_audited(store, trail):
    saved = record(ServiceOrder(contract_ref=REF, kind="start", issued_on=day(-1), note=" OS n°1 "), store,
                   user_id=" u9 ", user_name=" Achats ")
    assert (saved.recorded_by, saved.recorded_by_name, saved.note) == ("u9", "Achats", "OS n°1")
    [event] = trail
    assert (event.action, event.target, event.actor) == ("proc_execution.service_orders_recorded",
                                                         f"contract:{REF}", "u9")
    assert event.human_confirmed and event.details == {"phase": "service_orders", "record_id": 1, "has_note": True}
    assert "OS n°1" not in event.model_dump_json()
