"""The "Done when" of #56: one contract followed from its plan line to final settlement.
Every figure is computed by code and asserted numerically; synthetic lot, invented amounts."""
from decimal import Decimal

import pytest

from modules.proc_contracts import service
from modules.proc_contracts.contract import PHASES, EntryRejected, LifecycleEvent
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.proc_contracts.tests.record_helpers import (
    LOT, acceptance, amendment, bid, day, guarantee, order, record, release, repo_with, session, signed_lot,
    statement,
)

ALL_PHASES = ["planning", "bids", "committee_sessions", "contract", "service_orders", "payment_statements",
              "amendments", "acceptances", "guarantees"]


def settled_repo():
    repo = repo_with(signed_lot(), plan_link=3)
    record(repo, bid(bidder="Entreprise A", amount="95000.000"))
    record(repo, bid(bidder="Entreprise B", amount="100000.000"))
    record(repo, session(on=-200, body="opening"))
    record(repo, session(on=-165, body="markets_commission", opinion="favourable"))
    held = record(repo, guarantee(on=-95, guarantee="performance", amount="3000.000"))
    record(repo, order(on=-90))
    record(repo, statement(on=-89, statement="advance", number=1, amount="10000.000"))
    record(repo, amendment(on=-50, number=1, amount_delta="5000.500", days_delta=30))
    record(repo, statement(on=-60, statement="interim", number=2, amount="60000.000"))
    record(repo, acceptance(on=-20, acceptance="provisional"))
    record(repo, statement(on=-15, statement="final", number=3, amount="35000.500"))
    record(repo, acceptance(on=-10, acceptance="final"))
    record(repo, release(held.id, on=-10))
    return repo


def test_one_contract_from_plan_to_final_settlement():
    rec = service.contract_record(LOT, AS_OF, settled_repo())
    assert rec.stage == "settled"
    assert rec.missing_phases == []
    assert [p.phase for p in rec.phases] == ALL_PHASES == list(PHASES)
    assert all(p.covered for p in rec.phases)                              # amendments too
    assert (rec.plan_line.plan_n, rec.plan_line.status) == (3, "confirmed")
    assert rec.original_amount == Decimal("100000.000")
    assert rec.current_amount == Decimal("105000.500")
    assert rec.total_paid == Decimal("105000.500")
    assert (rec.contract_days, rec.current_days) == (180, 210)
    assert rec.outstanding_guarantees == Decimal("0.000")
    assert rec.flags == [] and rec.simulated is False
    assert all(e.flags == [] for e in rec.timeline)
    ordered = [(e.entry.on, e.id) for e in rec.timeline]
    assert ordered == sorted(ordered) and len(ordered) == 13
    assert [e.entry.kind for e in rec.timeline][:3] == ["bid", "bid", "committee_session"]   # by date, then id


def test_phase_sources_say_where_each_fact_comes_from():
    phases = {p.phase: (p.source, p.entries) for p in service.contract_record(LOT, AS_OF, settled_repo()).phases}
    assert phases["planning"] == ("plan_link", 0)
    assert phases["contract"] == ("import", 0)                   # the signature date comes from AFI's file
    assert phases["bids"] == ("recorded", 2)
    assert phases["payment_statements"] == ("recorded", 3)
    assert phases["guarantees"] == ("recorded", 2)               # lodged and released


def test_signature_recorded_by_a_person_is_labelled_recorded():
    repo = repo_with(signed_lot(status="approved_waiting_signature", signature_date=None))
    service.record_event(LifecycleEvent(lot_id=LOT, step="signature_date", on=day(-100), recorded_by="agent-test",
                                        confirmed=True), AS_OF, repo)
    contract_phase = next(p for p in service.contract_record(LOT, AS_OF, repo).phases if p.phase == "contract")
    assert (contract_phase.covered, contract_phase.source) == (True, "recorded")


def test_tendering_lot_lists_only_reached_phases():
    repo = repo_with(lot(11, "opened", opening=-10))                       # no plan line, nothing else
    rec = service.contract_record(LOT, AS_OF, repo)
    assert rec.stage == "tendering"
    assert rec.missing_phases == ["planning", "bids"]
    assert "acceptances" not in rec.missing_phases and "guarantees" not in rec.missing_phases
    assert rec.original_amount is None and rec.total_paid == Decimal("0.000")


def test_missing_phases_grow_with_the_stage():
    repo = repo_with(signed_lot(), plan_link=3)
    record(repo, order(on=-90))
    rec = service.contract_record(LOT, AS_OF, repo)
    assert rec.stage == "in_execution"
    assert rec.missing_phases == ["bids"]                                  # nobody recorded the offers
    record(repo, acceptance(on=-20))
    rec = service.contract_record(LOT, AS_OF, repo)
    assert rec.stage == "provisionally_accepted"
    assert rec.missing_phases == ["bids", "payment_statements"]            # amendments are optional


def test_simulated_entry_marks_the_record():
    repo = repo_with(signed_lot(), plan_link=3)
    record(repo, order(on=-90, label="simulé"))
    rec = service.contract_record(LOT, AS_OF, repo)
    assert rec.simulated is True and "simulated_entries" in rec.flags
    assert service.contract_record(LOT, AS_OF, repo_with(signed_lot())).simulated is False


def test_record_as_known_on_an_earlier_day_hides_later_facts():
    repo = settled_repo()
    rec = service.contract_record(LOT, day(-55), repo)
    assert rec.stage == "in_execution"
    # known by then: 2 bids, 2 sessions, the guarantee, the start order, the advance and the interim statement
    assert len(rec.timeline) == 8
    assert rec.total_paid == Decimal("70000.000") and rec.current_amount == Decimal("100000.000")   # amendment is -50
    assert service.contract_record(LOT, day(-50), repo).current_amount == Decimal("105000.500")
    assert service.contract_record(LOT, day(-101), repo).stage == "awarded"   # signature_date is -100


def test_unknown_lot_is_rejected():
    with pytest.raises(EntryRejected, match="lot inconnu"):
        service.contract_record("999", AS_OF, repo_with(signed_lot()))


LADDER = [
    ("not_planned", {}),
    ("planned", {"plan": True}),
    ("tendering", {"opening": -200}),
    ("awarded", {"board_date": -150}),
    ("signed", {"signature_date": -100}),
    ("in_execution", {"entry": lambda: order(on=-90)}),
    ("provisionally_accepted", {"entry": lambda: acceptance(on=-20)}),
    ("finally_accepted", {"entry": lambda: acceptance(on=-10, acceptance="final")}),
    ("settled", {"entry": lambda: statement(on=-9, statement="final", number=1)}),
]


@pytest.mark.parametrize("k", range(len(LADDER)))
def test_stage_ladder(k):
    """Each step added moves the stage up exactly one notch."""
    dates, plan, entries = {}, None, []
    for _, step in LADDER[:k + 1]:
        dates |= {key: v for key, v in step.items() if key not in ("plan", "entry")}
        plan = 3 if step.get("plan") else plan
        if "entry" in step:
            entries.append(step["entry"]())
    repo = repo_with(lot(11, "signed", **dates), plan_link=plan)
    for e in entries:
        record(repo, e)
    assert service.contract_record(LOT, AS_OF, repo).stage == LADDER[k][0]
