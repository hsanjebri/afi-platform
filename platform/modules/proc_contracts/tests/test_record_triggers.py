"""Triggers and the bus event of an entry (#56): the trigger names a rules_draft.yaml trigger, the event
never carries a bidder, an amount, a note or a name."""
import json

import pytest

from kernel.events import bus
from modules.proc_contracts import service
from modules.proc_contracts.contract import ENTRY_TRIGGERS
from modules.proc_contracts.tests.record_helpers import (
    acceptance, bid, record, repo_with, signed_lot, statement,
)
from modules.proc_rules.contract import get_catalogue


@pytest.fixture
def repo():
    return repo_with(signed_lot())


def test_interim_statement_carries_provisional_statement_received(repo):
    assert record(repo, statement(statement="interim")).trigger == "provisional_statement_received"


def test_advance_statement_has_no_trigger(repo):
    assert record(repo, statement(statement="advance")).trigger is None


def test_final_statement_has_no_trigger(repo):
    assert record(repo, statement(statement="final")).trigger is None


def test_final_acceptance_carries_final_acceptance(repo):
    assert record(repo, acceptance(acceptance="final")).trigger == "final_acceptance"
    assert record(repo, acceptance(acceptance="provisional")).trigger == "acceptance"


def test_bid_has_no_trigger(repo):
    assert record(repo, bid()).trigger is None


def test_every_trigger_exists_in_the_rule_catalogue():
    catalogue = {rule.get("trigger") for rule in get_catalogue().deadlines.values()}
    assert ENTRY_TRIGGERS and set(ENTRY_TRIGGERS.values()) <= catalogue


def test_recording_publishes_entry_recorded_without_bidder_or_amount(repo):
    seen = []
    bus.subscribe("proc_contracts.entry_recorded", seen.append)
    try:
        saved = record(repo, bid(bidder="Entreprise Fictive SARL", amount="91234.567", note="vu au PV",
                                 recorded_by="Marie Fictive"))
    finally:
        bus.unsubscribe("proc_contracts.entry_recorded", seen.append)
    (event,) = seen
    assert {"id", "lot_id", "kind", "subkind", "on", "phase", "trigger", "label"} <= set(event.payload)
    assert (event.payload["id"], event.payload["kind"], event.payload["phase"], event.payload["label"]) == (
        saved.id, "bid", "bids", "recorded")
    text = json.dumps(event.payload)
    for secret in ("bidder", "amount", "note", "recorded_by", "Entreprise Fictive", "91234", "vu au PV",
                   "Marie Fictive"):
        assert secret not in text, secret


def test_event_name_is_not_a_bf18_verb():
    from modules.audit.contract import requires_validation
    assert requires_validation("proc_contracts.entry_recorded") is False


def test_a_rejected_entry_publishes_nothing(repo):
    seen = []
    bus.subscribe("proc_contracts.entry_recorded", seen.append)
    try:
        with pytest.raises(Exception):
            record(repo, bid(confirmed=False))
    finally:
        bus.unsubscribe("proc_contracts.entry_recorded", seen.append)
    assert seen == [] and service.list_entries(repo=repo) == []
