"""A re-import of AFI's file never touches the contract record (#56). Synthetic lots only."""
from decimal import Decimal

from modules.proc_contracts import service
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.record_helpers import LOT, order, record, repo_with, signed_lot, statement


def test_entries_survive_a_reimport_of_the_same_lot():
    repo = repo_with(signed_lot())
    record(repo, order(on=-90))
    record(repo, statement(on=-60, amount="1000.250"))
    report = service.replace_all([signed_lot()], [], repo, AS_OF)
    assert report.orphan_entries == []
    rec = service.contract_record(LOT, AS_OF, repo)
    assert len(rec.timeline) == 2 and rec.total_paid == Decimal("1000.250")


def test_lot_that_vanishes_from_the_file_is_reported_and_keeps_its_entries():
    repo = repo_with(signed_lot())
    record(repo, order(on=-90))
    report = service.replace_all([], [], repo, AS_OF)                      # the file no longer holds tender 11
    assert report.orphan_entries == [LOT]
    assert [e.entry.lot_id for e in service.list_entries(repo=repo)] == [LOT]


def test_orphans_are_listed_once_per_lot_in_order():
    repo = repo_with(signed_lot())
    record(repo, order(on=-90))
    record(repo, statement(on=-60))
    assert service.replace_all([], [], repo, AS_OF).orphan_entries == [LOT]


def test_relabelled_lot_is_flagged_on_the_record():
    repo = repo_with(signed_lot())
    record(repo, order(on=-90))
    service.replace_all([signed_lot(lot="Lot 2")], [], repo, AS_OF)       # AFI renamed the lot
    flags = service.contract_record(LOT, AS_OF, repo).flags
    assert any(f.startswith("lot_changed_since_recording") for f in flags)
