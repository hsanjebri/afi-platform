"""Flags of the contract record (#56): an entry out of the usual order is kept and labelled, never blocked.
Each flag is tested on both sides of its boundary; the same day is never flagged."""
import pytest

from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.record_helpers import (
    acceptance, bid, guarantee, order, record, release, repo_with, signed_lot, statement,
)


@pytest.fixture
def repo():
    return repo_with(signed_lot())          # opening -200, signature -100


def flags(rec):
    return rec.flags


def test_bid_on_opening_day_not_flagged(repo):
    assert flags(record(repo, bid(on=-200))) == []


def test_bid_after_opening_flagged(repo):
    assert flags(record(repo, bid(on=-199))) == ["bid_after_opening"]


def test_execution_entry_on_signature_day_not_flagged(repo):
    assert flags(record(repo, order(on=-100))) == []


def test_execution_entry_before_signature_flagged(repo):
    assert flags(record(repo, order(on=-101))) == ["before_signature"]


def test_execution_entry_without_signature_flagged():
    repo = repo_with(signed_lot(status="approved_waiting_signature", signature_date=None))
    assert flags(record(repo, order(on=-90))) == ["no_signature_recorded"]
    assert flags(record(repo, guarantee(on=-90))) == ["no_signature_recorded"]
    assert flags(record(repo, guarantee(on=-90, guarantee="bid"))) == []     # a bid guarantee is not execution


def test_statement_same_day_as_start_order_not_flagged(repo):
    record(repo, order(on=-90))
    assert flags(record(repo, statement(on=-90))) == []


def test_statement_before_start_order_flagged(repo):
    record(repo, order(on=-90))
    assert flags(record(repo, statement(on=-91))) == ["statement_before_start_order"]


def test_statement_without_start_order_flagged(repo):
    assert flags(record(repo, statement(on=-60))) == ["statement_before_start_order"]


def test_advance_before_start_order_not_flagged(repo):
    record(repo, order(on=-90))
    assert flags(record(repo, statement(on=-95, statement="advance"))) == []


def test_final_acceptance_same_day_as_provisional_not_flagged(repo):
    record(repo, acceptance(on=-20))
    assert flags(record(repo, acceptance(on=-20, acceptance="final"))) == []


def test_final_acceptance_before_provisional_flagged(repo):
    record(repo, acceptance(on=-20))
    assert flags(record(repo, acceptance(on=-21, acceptance="final"))) == ["final_acceptance_before_provisional"]


def test_final_acceptance_without_provisional_flagged(repo):
    assert flags(record(repo, acceptance(on=-20, acceptance="final"))) == ["final_acceptance_before_provisional"]


def test_retention_released_on_final_acceptance_day_not_flagged(repo):
    held = record(repo, guarantee(guarantee="retention"))
    record(repo, acceptance(on=-20))
    record(repo, acceptance(on=-10, acceptance="final"))
    assert flags(record(repo, release(held.id, on=-10))) == []


def test_retention_released_before_final_acceptance_flagged(repo):
    held = record(repo, guarantee(guarantee="retention"))
    record(repo, acceptance(on=-20))
    record(repo, acceptance(on=-10, acceptance="final"))
    assert flags(record(repo, release(held.id, on=-11))) == ["guarantee_released_before_final_acceptance"]


def test_performance_released_with_no_final_acceptance_flagged(repo):
    held = record(repo, guarantee())
    assert flags(record(repo, release(held.id, on=-10))) == ["guarantee_released_before_final_acceptance"]


def test_bid_guarantee_release_never_flagged(repo):
    held = record(repo, guarantee(on=-201, guarantee="bid"))
    assert flags(record(repo, release(held.id, on=-150))) == []        # no final acceptance, still no flag


def test_resume_after_stop_not_flagged_same_day_included(repo):
    record(repo, order(on=-90))
    record(repo, order(on=-80, order="stop"))
    assert flags(record(repo, order(on=-80, order="resume", number="OS-3"))) == []


def test_resume_without_stop_flagged(repo):
    assert flags(record(repo, order(on=-70, order="resume"))) == ["resume_without_stop"]


def test_second_resume_after_one_stop_flagged(repo):
    record(repo, order(on=-80, order="stop"))
    record(repo, order(on=-70, order="resume"))
    assert flags(record(repo, order(on=-60, order="resume"))) == ["resume_without_stop"]


def test_flags_are_stored_with_the_entry(repo):
    rec = record(repo, bid(on=-199))
    assert repo.entries[0].flags == ["bid_after_opening"] and rec.entry.on != AS_OF
