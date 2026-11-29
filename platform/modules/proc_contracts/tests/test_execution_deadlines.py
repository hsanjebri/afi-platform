"""Deadlines of articles 101 to 104 derived from recorded entries (pure calls on in-memory entries)."""
from datetime import UTC, datetime, timedelta

import pytest

from modules.proc_contracts import contract_record as cr
from modules.proc_contracts import service
from modules.proc_contracts.contract import ExecutionDeadline, ExecutionEvent, RecordedEntry
from modules.proc_contracts.execution_deadlines import CLOSERS, execution_deadlines
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.record_helpers import (
    LOT, _e, acceptance, day, record, repo_with, signed_lot, statement,
)
from modules.proc_rules import contract as rules

D = -100          # day offset of the first fact; every as_of below is relative to it
LATE = AS_OF + timedelta(days=400)
_ids = iter(range(1, 10_000))


def ev(event: str, on: int, of: RecordedEntry | None = None, **kw) -> ExecutionEvent:
    return _e(ExecutionEvent, on, event=event, of_entry=of.id if of else None, **kw)


def rec(entry, id: int | None = None) -> RecordedEntry:
    return RecordedEntry(id=id or next(_ids), entry=entry, n=11, lot_label="Lot 1", phase=cr.phase_of(entry),
                         trigger=cr.trigger_of(entry), recorded_at=datetime(2026, 1, 1, tzinfo=UTC))


def derive(entries, as_of=LATE, **kw):
    return execution_deadlines(signed_lot(), entries, as_of, **kw)


def by_rule(deadlines, rule_id):
    return [d for d in deadlines if d.rule_id == rule_id]


def one(deadlines, rule_id) -> ExecutionDeadline:
    found = by_rule(deadlines, rule_id)
    assert len(found) == 1, [d.rule_id for d in deadlines]
    return found[0]


def test_due_dates_match_deadline_for():
    stmt = rec(statement(D))
    delivery = rec(ev("delivery", D))
    accepted = rec(ev("statement_accepted", D, stmt))
    received = rec(ev("payment_order_received", D, stmt))
    prov = rec(acceptance(D, "provisional"))
    final = rec(acceptance(D, "final"))
    settled = rec(ev("settlement_received", D))
    deadlines = derive([stmt, delivery, accepted, received, prov, final, settled])
    assert {d.rule_id for d in deadlines} == set(CLOSERS)
    for d in deadlines:
        assert d.due == rules.deadline_for(d.rule_id, day(D)).value
        assert d.started_on == day(D)


def test_works_statement_8_days_boundary():
    stmt = rec(statement(D))
    at = lambda k, extra=(): one(derive([stmt, *extra], as_of=day(k)), "works_statement_acceptance")  # noqa: E731
    d8 = at(D + 8)
    assert (d8.state, d8.days_left, d8.obligation) == ("open", 0, "act")
    assert at(D + 9).state == "overdue" and at(D + 9).days_left == -1
    on_time = at(D + 9, [rec(ev("statement_accepted", D + 8, stmt))])
    assert (on_time.state, on_time.days_left) == ("met", None)
    late = at(D + 9, [rec(ev("statement_accepted", D + 9, stmt))])
    assert late.state == "met_late"


def test_historical_read_ignores_later_trigger_and_closer():
    stmt = rec(statement(D))
    accepted = rec(ev("statement_accepted", D + 5, stmt))
    later_stmt = rec(statement(D + 4, number=2))
    entries = [stmt, accepted, later_stmt]
    past = derive(entries, as_of=day(D + 3))
    only = one(past, "works_statement_acceptance")
    assert (only.state, only.closed_by, only.trigger_entry) == ("open", None, stmt.id)
    assert not by_rule(past, "payment_order")
    assert len(derive(entries, as_of=day(D + 4))) == 2          # the second statement appears on D+4
    assert one(derive(entries, as_of=day(D + 5)), "payment_order")


def test_supplies_closed_by_acceptance_on_or_after_delivery():
    delivery = rec(ev("delivery", D))
    before = one(derive([delivery, rec(acceptance(D - 1))]), "supplies_services_acceptance")
    assert (before.state, before.closed_by) == ("overdue", None)
    same = rec(acceptance(D))
    closed = one(derive([delivery, same]), "supplies_services_acceptance")
    assert (closed.state, closed.closed_by) == ("met", same.id)
    final = rec(acceptance(D + 16, "final"))
    assert one(derive([delivery, final]), "supplies_services_acceptance").state == "met_late"


def test_payment_chain_statement_to_payment():
    stmt = rec(statement(D))
    chain = [stmt, rec(ev("statement_accepted", D + 2, stmt)), rec(ev("payment_ordered", D + 10, stmt)),
             rec(ev("payment_order_received", D + 12, stmt)), rec(ev("payment_made", D + 20, stmt))]
    deadlines = derive(chain)
    assert [d.rule_id for d in sorted(deadlines, key=lambda d: d.rule_id)] == [
        "payment_by_accountant", "payment_order", "works_statement_acceptance"]
    assert len(deadlines) == 3
    assert all(d.state == "met" and d.about_entry == stmt.id for d in deadlines)
    assert all("trigger_is_payment_order_date" not in d.flags for d in deadlines)


def test_payment_order_received_falls_back_to_order_date_with_flag():
    stmt = rec(statement(D))
    ordered = rec(ev("payment_ordered", D + 10, stmt))
    d = one(derive([stmt, ordered]), "payment_by_accountant")
    assert (d.trigger, d.trigger_entry, d.started_on) == ("payment_order_received", ordered.id, day(D + 10))
    assert d.due == day(D + 25) and "trigger_is_payment_order_date" in d.flags
    both = derive([stmt, ordered, rec(ev("payment_order_received", D + 12, stmt))])
    d2 = one(both, "payment_by_accountant")
    assert d2.started_on == day(D + 12) and "trigger_is_payment_order_date" not in d2.flags


def test_payment_order_flags_special_case_not_applied():
    stmt = rec(statement(D))
    d = one(derive([stmt, rec(ev("statement_accepted", D, stmt))]), "payment_order")
    assert d.due == day(D + 30) and "special_case_days_not_applied" in d.flags
    assert "special_case_days_not_applied" not in one(derive([stmt]), "works_statement_acceptance").flags


def test_two_statements_have_independent_chains():
    s1, s2 = rec(statement(D)), rec(statement(D + 1, number=2))
    accepted2 = rec(ev("statement_accepted", D + 2, s2))
    works = by_rule(derive([s1, s2, accepted2]), "works_statement_acceptance")
    states = {d.about_entry: d.state for d in works}
    assert states == {s1.id: "overdue", s2.id: "met"}


def test_refusal_closes_statement_acceptance_and_regularization_restarts_payment_order():
    stmt = rec(statement(D))
    refused = rec(ev("payment_refused", D + 3, stmt))
    regular = rec(ev("file_regularized", D + 10, stmt))
    deadlines = derive([stmt, refused, regular], as_of=day(D + 11))
    works = one(deadlines, "works_statement_acceptance")
    assert (works.state, works.closed_by) == ("met", refused.id)
    order = one(deadlines, "payment_order")
    assert (order.trigger_entry, order.started_on, order.due, order.state) == (
        regular.id, day(D + 10), day(D + 40), "open")


def test_refusal_window_lapses_without_overdue():
    prov = rec(acceptance(D, "provisional"))
    w = one(derive([prov], as_of=day(D + 15)), "payment_refusal_notice")
    assert (w.state, w.obligation) == ("open", "window")
    assert one(derive([prov], as_of=day(D + 16)), "payment_refusal_notice").state == "lapsed"
    refused = rec(ev("payment_refused", D + 5, prov))
    assert one(derive([prov, refused]), "payment_refusal_notice").state == "met"
    assert one(derive([prov, rec(ev("payment_refused", D + 20, prov))]), "payment_refusal_notice").state == "met_late"


def test_final_acceptance_starts_90_days_closed_by_final_statement():
    final = rec(acceptance(D, "final"))
    at = lambda k, extra=(): one(derive([final, *extra], as_of=day(k)), "final_settlement_submission")  # noqa: E731
    assert (at(D + 90).state, at(D + 90).days_left) == ("open", 0)
    assert at(D + 91).state == "overdue"
    assert at(D + 91, [rec(statement(D + 90, "final", 3))]).state == "met"
    assert at(D + 91, [rec(statement(D + 91, "final", 3))]).state == "met_late"


def test_final_statement_starts_no_works_acceptance():
    assert derive([rec(statement(D, "final", 3))]) == []


def test_settlement_review_20_days_closed_by_settlement_reviewed():
    received = rec(ev("settlement_received", D))
    at = lambda k, extra=(): one(derive([received, *extra], as_of=day(k)), "final_settlement_review")  # noqa: E731
    assert at(D + 20).state == "open" and at(D + 21).state == "overdue"
    assert at(D + 21, [rec(ev("settlement_reviewed", D + 20))]).state == "met"
    assert at(D + 30, [rec(ev("settlement_reviewed", D + 21))]).state == "met_late"


def test_correction_moves_the_deadline_and_the_old_entry_starts_none():
    old = rec(statement(D))
    new = rec(statement(D + 5, correction=True, corrects=old.id, note="date corrigée"))
    d = one(derive([old, new]), "works_statement_acceptance")
    assert (d.trigger_entry, d.started_on, d.due) == (new.id, day(D + 5), day(D + 13))


def test_event_pointing_at_a_corrected_statement_follows_the_correction():
    old = rec(statement(D))
    accepted = rec(ev("statement_accepted", D + 2, old))
    new = rec(statement(D, correction=True, corrects=old.id, note="montant corrigé"))
    deadlines = derive([old, accepted, new])
    works = one(deadlines, "works_statement_acceptance")
    assert (works.trigger_entry, works.about_entry, works.state) == (new.id, new.id, "met")
    assert one(deadlines, "payment_order").about_entry == new.id


def test_shipped_rules_read_to_confirm_without_version():
    stmt = rec(statement(D))
    chain = [stmt, rec(ev("delivery", D)), rec(ev("statement_accepted", D, stmt)),
             rec(ev("payment_order_received", D, stmt)), rec(acceptance(D, "final")), rec(ev("settlement_received", D))]
    deadlines = derive(chain)
    assert len(deadlines) >= 6
    for d in deadlines:
        assert (d.rule_status, d.kind, d.article, d.version) == ("to_confirm", "legal", None, None)
        assert "to_confirm" in d.flags and d.source.startswith("Art. 10")


def test_status_and_version_follow_proc_rules(monkeypatch):
    real = rules.rules_for_trigger
    monkeypatch.setattr(rules, "rules_for_trigger", lambda t, cat=None: [
        r.model_copy(update={"status": "active", "article": "101", "version": "v-test"}) for r in real(t, cat)])
    d = one(derive([rec(statement(D))]), "works_statement_acceptance")
    assert (d.rule_status, d.article, d.version) == ("active", "101", "v-test")
    import inspect

    from modules.proc_contracts import execution_deadlines as module
    assert '"active"' not in inspect.getsource(module)


def test_rule_without_closer_is_a_window_flagged_no_closing_event_known():
    cat = rules.get_catalogue()
    extra = {"id": "extra_on_delivery", "kind": "legal", "source": "Art. 999", "status": "to_confirm",
             "trigger": "delivery", "days": 5, "citation": {"text": "decree", "article": "999"}}
    clone = type(cat)({**cat.data, "deadlines": [*cat.data["deadlines"], extra]})
    d = one(derive([rec(ev("delivery", D))], cat=clone), "extra_on_delivery")
    assert (d.obligation, d.state) == ("window", "lapsed") and "no_closing_event_known" in d.flags
    assert one(derive([rec(ev("delivery", D))], cat=clone), "supplies_services_acceptance").obligation == "act"


def test_simulated_entry_marks_the_deadline_simulated():
    stmt = rec(statement(D, label="simulé"))
    d = one(derive([stmt]), "works_statement_acceptance")
    assert d.simulated and "simulated_entry" in d.flags
    closer = rec(ev("statement_accepted", D + 1, stmt, label="simulé"))
    assert one(derive([rec(statement(D)), closer]), "works_statement_acceptance").simulated is False   # other root
    real = rec(statement(D))
    assert one(derive([real, rec(ev("statement_accepted", D + 1, real, label="simulé"))]),
               "works_statement_acceptance").simulated
    assert not one(derive([rec(statement(D))]), "works_statement_acceptance").simulated


def test_answer_before_trigger_still_closes_and_is_flagged():
    delivery = rec(ev("delivery", D))
    d = one(derive([delivery, rec(acceptance(D))]), "supplies_services_acceptance")
    assert "answered_before_trigger" not in d.flags
    stmt = rec(statement(D))
    early = rec(ev("payment_refused", D - 1, stmt))
    d = one(derive([stmt, early]), "works_statement_acceptance")
    assert d.state == "met" and "answered_before_trigger" in d.flags


def test_deadline_has_no_amount_or_name():
    fields = set(ExecutionDeadline.model_fields)
    assert not {f for f in fields if any(w in f for w in ("amount", "bidder", "note", "recorded_by", "name"))}


def test_no_entries_no_deadlines():
    assert derive([]) == []
    assert derive([rec(statement(D, "advance"))]) == []


def test_contract_record_carries_deadlines():
    repo = repo_with(signed_lot(), plan_link=3)
    stmt = record(repo, statement(D))
    record(repo, ev("statement_accepted", D + 5, stmt))
    now = service.contract_record(LOT, AS_OF, repo)
    assert {d.rule_id for d in now.deadlines} == {"works_statement_acceptance", "payment_order"}
    past = service.contract_record(LOT, day(D + 3), repo)
    assert [(d.rule_id, d.state) for d in past.deadlines] == [("works_statement_acceptance", "open")]
    assert service.contract_record(LOT, day(D - 1), repo).deadlines == []


@pytest.mark.parametrize("rule_id", sorted(CLOSERS))
def test_every_closer_rule_exists_in_the_catalogue(rule_id):
    assert rules.get_deadline(rule_id).id == rule_id


@pytest.mark.parametrize("rule_id, trigger_entries, days", [
    ("works_statement_acceptance", lambda: [rec(statement(D))], 8),
    ("supplies_services_acceptance", lambda: [rec(ev("delivery", D))], 15),
    ("payment_refusal_notice", lambda: [rec(acceptance(D, "provisional"))], 15),
    ("payment_order", lambda: [rec(statement(D)), rec(ev("statement_accepted", D, rec(statement(D))))], 30),
    ("payment_by_accountant", lambda: [rec(ev("payment_order_received", D))], 15),
    ("final_settlement_submission", lambda: [rec(acceptance(D, "final"))], 90),
    ("final_settlement_review", lambda: [rec(ev("settlement_received", D))], 20),
])
def test_due_dates_are_literal_calendar_day_counts(rule_id, trigger_entries, days):
    """Literal expectations, independent of deadline_for: trigger day D, due = D + days calendar days."""
    start = day(D)
    d = one(derive(trigger_entries()), rule_id)
    assert (d.due - start).days == days
    assert d.due == start + timedelta(days=days)
