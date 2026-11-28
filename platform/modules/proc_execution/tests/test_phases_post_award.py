"""#68 regression: the seven phases of a contract's life after the award each need a table and a typed record.

Before the change proc_execution stored delivery dates only: no signed contract, order, statement, amendment,
acceptance, guarantee or final settlement could be recorded."""
from datetime import date
from decimal import Decimal
from typing import get_args

import pytest

from modules.proc_execution import service
from modules.proc_execution.adapters import sql
from modules.proc_execution.contract import (
    POST_AWARD_PHASES, SCHEMA, Acceptance, Amendment, ExecutionPhase, FinalSettlement, Guarantee, PaymentStatement,
    ServiceOrder, SignedContract,
)
from modules.proc_execution.tests.phase_helpers import (  # noqa: F401
    AS_OF, NEW_REF, REF, day, known_lots, record, store, trail,
)

# one valid record per phase, in the order a contract lives; each is accepted after the ones before it
LIFE = [
    SignedContract(contract_ref=NEW_REF, lot_id="11", signed_on=day(-60), amount_excl_vat=Decimal("500000.500"),
                   duration_days=90, daily_rate="1/1000", note="signé"),
    ServiceOrder(contract_ref=NEW_REF, kind="start", issued_on=day(-50)),
    PaymentStatement(contract_ref=NEW_REF, kind="advance", amount_excl_vat=Decimal("100000"),
                     submitted_on=day(-45), paid_on=day(-40)),
    Amendment(contract_ref=NEW_REF, signed_on=day(-30), amount_delta=Decimal("1000.250"), days_delta=10),
    Acceptance(contract_ref=NEW_REF, kind="provisional", on=day(-10), with_reserves=True),
    Guarantee(contract_ref=NEW_REF, kind="definitive", amount=Decimal("25000"), issued_on=day(-55)),
    Acceptance(contract_ref=NEW_REF, kind="final", on=day(-5)),
    FinalSettlement(contract_ref=NEW_REF, settled_on=day(-1), balance_excl_vat=Decimal("-0.500"),
                    penalties_withheld=Decimal("12.345")),
]


def test_post_award_phases_have_a_declared_table():
    assert set(POST_AWARD_PHASES) == set(get_args(ExecutionPhase)) and len(POST_AWARD_PHASES) == 7
    declared = set(sql.metadata.tables)                      # "proc_execution.<table>", no database needed
    assert {f"{SCHEMA}.{table}" for table in POST_AWARD_PHASES.values()} <= declared
    assert {phase: table.fullname for phase, table in sql._PHASE_TABLES.items()} == {
        phase: f"{SCHEMA}.{table}" for phase, table in POST_AWARD_PHASES.items()}


def test_every_phase_round_trips_in_memory(store):
    assert {r.phase for r in LIFE} == set(POST_AWARD_PHASES)
    saved = [record(r, store) for r in LIFE]
    assert all(s.id is not None and s.recorded_by == "u1" and s.recorded_at is not None for s in saved)
    for phase in POST_AWARD_PHASES:
        expected = [s for s in saved if s.phase == phase]
        assert service.phase_history(phase, NEW_REF, store=store) == expected
    assert service.phase_history("contract", NEW_REF, store=store)[0].amount_excl_vat == Decimal("500000.500")


def test_history_is_per_contract_and_oldest_first(store):
    for kind, offset in (("start", -20), ("stop", -10), ("resume", -5)):
        record(ServiceOrder(contract_ref=REF, kind=kind, issued_on=day(offset)), store)
    assert [o.kind for o in service.phase_history("service_orders", REF, store=store)] == ["start", "stop", "resume"]
    assert service.phase_history("service_orders", "S-02", store=store) == []

