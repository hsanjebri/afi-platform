"""Corrections and single occurrences (R6, R11, #56): a correction replaces, both rows stay."""
import pytest

from modules.proc_contracts import service
from modules.proc_contracts.contract import EntryRejected
from modules.proc_contracts.tests.helpers import AS_OF, lot
from modules.proc_contracts.tests.record_helpers import (
    LOT, acceptance, amendment, bid, guarantee, order, record, release, repo_with, session, signed_lot, statement,
)


@pytest.fixture
def repo():
    return repo_with(signed_lot(), lot(12, "signed", opening=-100, signature_date=-50))


def test_correction_without_note_is_rejected(repo):
    first = record(repo, bid())
    for note in (None, "   "):
        with pytest.raises(EntryRejected, match="note"):
            record(repo, bid(correction=True, corrects=first.id, note=note))
    assert len(repo.entries) == 1


def test_correction_without_target_or_with_unknown_target_is_rejected(repo):
    with pytest.raises(EntryRejected, match="corrects"):
        record(repo, bid(correction=True, note="montant corrigé"))
    with pytest.raises(EntryRejected, match="introuvable"):
        record(repo, bid(correction=True, corrects=99, note="montant corrigé"))


def test_correction_of_another_lot_is_rejected(repo):
    first = record(repo, bid())                                   # entry 1 belongs to lot 11
    with pytest.raises(EntryRejected, match="introuvable"):
        record(repo, bid(lot_id="12", correction=True, corrects=first.id, note="mauvais lot"))
    assert len(repo.entries) == 1


def test_correction_of_another_kind_is_rejected(repo):
    first = record(repo, bid())
    with pytest.raises(EntryRejected, match="même genre"):
        record(repo, session(correction=True, corrects=first.id, note="mauvais genre"))


def test_correction_of_a_superseded_entry_is_rejected(repo):
    first = record(repo, bid())
    second = record(repo, bid(amount="91000.000", correction=True, corrects=first.id, note="montant lu de travers"))
    with pytest.raises(EntryRejected, match="déjà été corrigée"):
        record(repo, bid(amount="92000.000", correction=True, corrects=first.id, note="encore"))
    third = record(repo, bid(amount="92000.000", correction=True, corrects=second.id, note="la dernière est la bonne"))
    assert third.id == 3                                          # correcting the current entry is fine


def test_second_start_order_is_rejected(repo):
    record(repo, order(on=-90))
    with pytest.raises(EntryRejected, match="démarrage"):
        record(repo, order(on=-89))
    assert record(repo, order(on=-80, order="stop")).id == 2     # stop and resume are not single


def test_second_start_order_as_correction_replaces_the_first(repo):
    first = record(repo, order(on=-90))
    second = record(repo, order(on=-88, correction=True, corrects=first.id, note="date du PV rectifiée"))
    rec = service.contract_record(LOT, AS_OF, repo)
    assert [(e.id, e.entry.on) for e in rec.timeline] == [(second.id, second.entry.on)]
    assert [e.id for e in service.list_entries(LOT, repo)] == [1, 2]


def test_single_acceptances_and_final_statement(repo):
    record(repo, acceptance(acceptance="provisional"))
    record(repo, acceptance(acceptance="final", on=-10))
    record(repo, statement(statement="final", number=3))
    with pytest.raises(EntryRejected, match="provisional"):
        record(repo, acceptance(acceptance="provisional", on=-19))
    with pytest.raises(EntryRejected, match="final"):
        record(repo, acceptance(acceptance="final", on=-9))
    with pytest.raises(EntryRejected, match="décompte final"):
        record(repo, statement(statement="final", number=4))


def test_duplicate_statement_number_is_rejected(repo):
    first = record(repo, statement(number=1))
    with pytest.raises(EntryRejected, match="n° 1"):
        record(repo, statement(number=1, amount="100.000"))
    assert record(repo, statement(number=2, amount="100.000")).id == 2
    # the same number is not a duplicate when it replaces the entry that holds it
    again = record(repo, statement(number=1, amount="59000.000", correction=True, corrects=first.id, note="chiffre"))
    assert again.entry.number == 1
    # amendments have their own numbering
    assert record(repo, amendment(number=1)).id == 4
    with pytest.raises(EntryRejected, match="avenant n° 1"):
        record(repo, amendment(number=1, days_delta=5))


def test_corrected_entry_leaves_the_timeline_but_stays_listed(repo):
    first = record(repo, bid(amount="90000.000"))
    record(repo, bid(amount="91000.000", correction=True, corrects=first.id, note="offre relue"))
    listed = service.list_entries(LOT, repo)
    assert [(e.id, e.superseded_by) for e in listed] == [(1, 2), (2, None)]
    rec = service.contract_record(LOT, AS_OF, repo)
    assert [e.id for e in rec.timeline] == [2]
    assert next(p for p in rec.phases if p.phase == "bids").entries == 1      # counted once


def test_guarantee_with_a_release_cannot_be_corrected(repo):
    lodged = record(repo, guarantee())
    record(repo, release(lodged.id))
    with pytest.raises(EntryRejected, match="mainlevée"):
        record(repo, guarantee(amount="3500.000", correction=True, corrects=lodged.id, note="montant"))
