from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from modules.proc_execution.contract import ContractNotFound, PaymentStatement
from modules.proc_or import payment_schedule as impl
from modules.proc_or.contract import PaymentScheduleRequest, PaymentToSchedule, payment_schedule
from modules.proc_rules.contract import deadline_for

TRIGGER = date(2026, 11, 2)


def stmt(special: bool = False, amount: str = "1000.000", sid: str = "s1") -> PaymentToSchedule:
    return PaymentToSchedule(statement_id=sid, amount_tnd=Decimal(amount), submitted_on=TRIGGER, special_case=special)


def run(as_of: date, *statements: PaymentToSchedule):
    return payment_schedule(PaymentScheduleRequest(as_of=as_of, statements=list(statements) or [stmt()]))


def test_order_and_payment_deadlines_numeric():
    p = run(date(2026, 12, 10)).payments[0]
    assert p.order_due == date(2026, 12, 2)          # 2026-11-02 + 30 days
    assert p.payment_due == date(2026, 12, 17)       # + 15 days
    assert p.proposed_payment_on == p.payment_due and p.days_left == 7


def test_special_case_45_days():
    p = run(date(2026, 12, 20), stmt(special=True)).payments[0]
    assert p.order_due == date(2026, 12, 17)         # + 45 days
    assert p.payment_due == date(2027, 1, 1)         # 45 + 15
    assert p.days_left == 12


def test_order_deadline_boundary_day_30():
    p = run(date(2026, 12, 2)).payments[0]
    assert "overdue" not in p.steps[0].flags and p.days_left == 15 and "overdue" not in p.flags


def test_order_deadline_boundary_day_31():
    p = run(date(2026, 12, 3)).payments[0]
    assert "overdue" in p.steps[0].flags and "overdue" not in p.flags and p.days_left == 14


def test_payment_deadline_boundary():
    on = run(date(2026, 12, 17))
    assert on.payments[0].days_left == 0 and "overdue" not in on.payments[0].flags and on.overdue_count == 0
    late = run(date(2026, 12, 18))
    assert late.payments[0].days_left == -1 and "overdue" in late.payments[0].flags and late.overdue_count == 1


def test_rule_status_propagated():
    res = run(date(2026, 12, 10))
    for step in res.payments[0].steps:
        assert (step.status, step.kind, step.source) == ("to_confirm", "legal", "Art. 103")
    assert "rule_to_confirm" in res.flags
    assert any(r.code == "rule_to_confirm" and "Art. 103" in r.text for r in res.explanation)


def test_limits_come_from_catalogue():
    steps = run(date(2026, 12, 10)).payments[0].steps
    assert steps[0].days == deadline_for("payment_order", TRIGGER).details["days"]
    assert steps[1].days == deadline_for("payment_by_accountant", steps[0].due).details["days"]
    assert (steps[0].days, steps[1].days) == (30, 15)
    assert steps[0].formula and steps[1].formula


def test_no_legal_date_flagged(monkeypatch):
    real = impl.deadline_for
    monkeypatch.setattr(impl, "deadline_for", lambda rule_id, *a, **k: real(rule_id, *a, **k).model_copy(
        update={"value": None, "details": {}}) if rule_id == "payment_by_accountant" else real(rule_id, *a, **k))
    p = run(date(2026, 12, 10)).payments[0]
    assert "no_legal_date" in p.flags and p.proposed_payment_on is None and p.payment_due is None
    assert p.days_left is None


def test_unknown_contract_raises(monkeypatch):
    def missing(phase, ref):
        raise ContractNotFound("Marché introuvable.")
    monkeypatch.setattr(impl, "phase_history", missing)
    with pytest.raises(ValueError):
        payment_schedule(PaymentScheduleRequest(as_of=date(2026, 12, 10), contract_ref="nope"))


def test_contract_source_keeps_unpaid_statements_only(monkeypatch):
    def rec(i, paid):
        return PaymentStatement(id=i, contract_ref="C1", kind="interim", amount_excl_vat=Decimal("500.500"),
                                submitted_on=TRIGGER, paid_on=paid)
    monkeypatch.setattr(impl, "phase_history", lambda phase, ref: [rec(1, date(2026, 11, 20)), rec(2, None)])
    res = payment_schedule(PaymentScheduleRequest(as_of=date(2026, 12, 10), contract_ref="C1"))
    assert [p.statement_id for p in res.payments] == ["C1:2"]
    assert res.total_tnd == Decimal("500.500")


def test_explanation_and_decision_marker():
    res = run(date(2026, 12, 10), stmt(amount="1000.250", sid="a"), stmt(amount="2000.500", sid="b"))
    assert res.label == "simulé" and res.requires_human_decision is True
    assert "Art. 103" in res.proposal_rule
    assert res.total_tnd == Decimal("3000.750")
    assert {r.item_id for r in res.explanation if r.item_id} == {"a", "b"}
    assert any("pas enregistrée" in a for a in res.assumptions)


def test_request_needs_exactly_one_source():
    with pytest.raises(ValidationError):
        PaymentScheduleRequest(as_of=date(2026, 12, 10))
    with pytest.raises(ValidationError):
        PaymentScheduleRequest(as_of=date(2026, 12, 10), statements=[stmt()], contract_ref="C1")
    with pytest.raises(ValidationError):
        PaymentToSchedule(statement_id="x", amount_tnd=Decimal("0"), submitted_on=TRIGGER)
