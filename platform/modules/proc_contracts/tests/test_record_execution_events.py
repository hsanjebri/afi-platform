"""The execution_event entry kind: facts of the payment chain and of the final settlement, recorded after they
happened. Validation, uniqueness through corrections, triggers, phases. Synthetic data only."""
import json
import typing
from datetime import UTC, datetime
from typing import get_args

import pytest

from kernel.events import bus
from modules.proc_contracts import service
from modules.proc_contracts.adapters.sql import _entry_to_row, _row_to_entry
from modules.proc_contracts.contract import EntryRejected, ExecutionEvent, ExecutionEventName
from modules.proc_contracts.contract_record import resolve_entry_id
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.record_helpers import (
    LOT, _e, acceptance, day, guarantee, order, record, repo_with, signed_lot, statement,
)

NEEDS_STATEMENT = ("statement_accepted", "file_regularized", "payment_ordered", "payment_order_received",
                   "payment_made")
EXPECTED_TRIGGER = {
    "delivery": "delivery", "statement_accepted": "rights_established_or_file_regularized",
    "payment_refused": None, "file_regularized": "rights_established_or_file_regularized",
    "payment_ordered": None, "payment_order_received": "payment_order_received", "payment_made": None,
    "settlement_received": "all_documents_received_by_commission", "settlement_reviewed": None,
}


def event(name, on=-30, of_entry=None, **kw):
    return _e(ExecutionEvent, on, event=name, of_entry=of_entry, **kw)


@pytest.fixture
def repo():
    return repo_with(signed_lot())


def with_statement(repo, **kw):
    return record(repo, statement(**kw))


def test_each_event_records_with_its_trigger(repo):
    names = get_args(ExecutionEventName)
    assert set(names) == set(EXPECTED_TRIGGER)
    for name in names:
        of_entry = None
        if name in NEEDS_STATEMENT or name == "payment_refused":
            of_entry = with_statement(repo, number=len(repo.entries) + 1).id
        saved = record(repo, event(name, of_entry=of_entry))
        assert saved.trigger == EXPECTED_TRIGGER[name], name
        assert saved.entry.kind == "execution_event"


def test_event_names_fit_the_subkind_column():
    assert all(len(name) <= 24 for name in get_args(ExecutionEventName))


def test_payment_ordered_without_of_entry_is_rejected(repo):
    with pytest.raises(EntryRejected, match="of_entry"):
        record(repo, event("payment_ordered"))
    assert repo.entries == []


def test_delivery_with_of_entry_is_rejected(repo):
    s = with_statement(repo)
    with pytest.raises(EntryRejected, match="of_entry"):
        record(repo, event("delivery", of_entry=s.id))


def test_of_entry_on_another_lot_is_rejected():
    other = signed_lot().model_copy(update={"id": "12", "n": 12})
    repo = repo_with(signed_lot(), other)
    s = record(repo, statement(lot_id="12"))
    with pytest.raises(EntryRejected, match="of_entry"):
        record(repo, event("payment_made", of_entry=s.id))


def test_of_entry_of_wrong_kind_is_rejected(repo):
    g = record(repo, guarantee())
    with pytest.raises(EntryRejected, match="ne peut pas viser"):
        record(repo, event("payment_made", of_entry=g.id))


def test_of_entry_superseded_is_rejected(repo):
    s = with_statement(repo)
    record(repo, statement(correction=True, corrects=s.id, note="date corrigée"))
    with pytest.raises(EntryRejected, match="of_entry"):
        record(repo, event("payment_made", of_entry=s.id))


def test_statement_accepted_on_an_advance_statement_is_rejected(repo):
    s = with_statement(repo, statement="advance")
    with pytest.raises(EntryRejected, match="ne peut pas viser"):
        record(repo, event("statement_accepted", of_entry=s.id))


def test_payment_refused_may_concern_an_acceptance(repo):
    a = record(repo, acceptance())
    assert record(repo, event("payment_refused", of_entry=a.id)).id


def test_second_payment_made_for_same_statement_is_rejected(repo):
    s = with_statement(repo)
    record(repo, event("payment_made", of_entry=s.id))
    with pytest.raises(EntryRejected, match="déjà enregistré"):
        record(repo, event("payment_made", of_entry=s.id))
    s2 = with_statement(repo, number=2)
    assert record(repo, event("payment_made", of_entry=s2.id)).id


def test_settlement_events_are_once_per_lot(repo):
    for name in ("settlement_received", "settlement_reviewed"):
        record(repo, event(name))
        with pytest.raises(EntryRejected, match="déjà enregistré"):
            record(repo, event(name))


def test_uniqueness_follows_corrections(repo):
    s = with_statement(repo)
    first = record(repo, event("statement_accepted", of_entry=s.id))
    s2 = record(repo, statement(correction=True, corrects=s.id, note="date corrigée"))
    with pytest.raises(EntryRejected, match="déjà enregistré"):
        record(repo, event("statement_accepted", of_entry=s2.id))
    fixed = record(repo, event("statement_accepted", of_entry=s2.id, correction=True, corrects=first.id,
                               note="date de l'acceptation corrigée"))
    assert fixed.id


def test_resolve_entry_id_follows_two_corrections(repo):
    s = with_statement(repo)
    s2 = record(repo, statement(correction=True, corrects=s.id, note="une"))
    s3 = record(repo, statement(correction=True, corrects=s2.id, note="deux"))
    entries = service.list_entries(repo=repo)
    assert resolve_entry_id(entries, s.id) == s3.id
    assert resolve_entry_id(entries, s3.id) == s3.id
    assert resolve_entry_id(entries, 999) == 999


def test_two_refusals_for_same_statement_are_accepted(repo):
    s = with_statement(repo)
    record(repo, event("payment_refused", of_entry=s.id))
    assert record(repo, event("payment_refused", of_entry=s.id, on=-29)).id
    record(repo, event("file_regularized", of_entry=s.id))
    assert record(repo, event("file_regularized", of_entry=s.id, on=-28)).id
    record(repo, event("delivery"))
    assert record(repo, event("delivery", on=-27)).id


def test_event_on_unsuccessful_lot_is_rejected():
    repo = repo_with(signed_lot(status="unsuccessful", signature_date=None, board_date=None))
    with pytest.raises(EntryRejected, match="infructueux"):
        record(repo, event("delivery"))


def test_unconfirmed_event_is_rejected(repo):
    with pytest.raises(EntryRejected, match="confirmation"):
        record(repo, event("delivery", confirmed=False))
    assert repo.entries == []


def test_future_event_is_rejected(repo):
    with pytest.raises(EntryRejected, match="date future"):
        record(repo, event("delivery", on=1))


def test_event_before_its_entry_is_flagged_same_day_is_not(repo):
    s = with_statement(repo, on=-30)
    assert "event_before_its_entry" in record(repo, event("statement_accepted", on=-31, of_entry=s.id)).flags
    assert "event_before_its_entry" not in record(repo, event("payment_ordered", on=-30, of_entry=s.id)).flags


def test_event_does_not_cover_a_phase(repo):
    record(repo, event("delivery"))
    record(repo, event("settlement_received"))
    rec = service.contract_record(LOT, AS_OF, repo)
    by = {p.phase: p for p in rec.phases}
    assert not by["acceptances"].covered and by["acceptances"].entries == 0
    assert not by["payment_statements"].covered and by["payment_statements"].entries == 0
    s = with_statement(repo)
    record(repo, event("payment_made", of_entry=s.id))
    by = {p.phase: p for p in service.contract_record(LOT, AS_OF, repo).phases}
    assert by["payment_statements"].entries == 1


def test_phase_of_events():
    from modules.proc_contracts.contract_record import phase_of
    assert phase_of(event("delivery")) == "acceptances"
    assert phase_of(event("settlement_reviewed")) == "payment_statements"


def test_event_does_not_change_the_stage(repo):
    record(repo, order(on=-90))
    before = service.contract_record(LOT, AS_OF, repo).stage
    s = with_statement(repo)
    stage_with_statement = service.contract_record(LOT, AS_OF, repo).stage
    for name in ("delivery", "settlement_received", "settlement_reviewed"):
        record(repo, event(name))
    record(repo, event("payment_made", of_entry=s.id))
    assert before == stage_with_statement == service.contract_record(LOT, AS_OF, repo).stage == "in_execution"


def test_entry_recorded_payload_has_no_amount_or_name(repo):
    s = with_statement(repo, amount="77777.777")
    seen = []
    bus.subscribe("proc_contracts.entry_recorded", seen.append)
    try:
        record(repo, event("payment_made", of_entry=s.id, note="réglé par virement", recorded_by="Marie Fictive"))
    finally:
        bus.unsubscribe("proc_contracts.entry_recorded", seen.append)
    (ev,) = seen
    assert (ev.payload["kind"], ev.payload["subkind"]) == ("execution_event", "payment_made")
    text = json.dumps(ev.payload)
    for secret in ("77777", "virement", "Marie Fictive", "recorded_by", "note"):
        assert secret not in text, secret


def test_sql_row_round_trip_keeps_event_and_of_entry(repo):
    s = with_statement(repo)
    saved = record(repo, event("payment_order_received", of_entry=s.id))
    row = _entry_to_row(saved) | {"id": 7}
    assert (row["kind"], row["subkind"], row["of_entry"]) == ("execution_event", "payment_order_received", s.id)
    back = _row_to_entry(row)
    assert back.entry == saved.entry and back.trigger == saved.trigger
