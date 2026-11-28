"""Committee sessions (#68): which body met, when, on which lots."""
import pytest
from pydantic import ValidationError

from modules.proc_contracts import service
from modules.proc_contracts.adapters.json_files import JsonRepository
from modules.proc_contracts.contract import PhaseRejected, ReadOnlyStore
from modules.proc_contracts.tests.helpers import AS_OF
from modules.proc_contracts.tests.phase_helpers import day, repo, session, trail  # noqa: F401


def record(repo, **over):
    return service.record_committee_session(session(**over), AS_OF, repo)


def test_session_requires_confirmation(repo):
    with pytest.raises(PhaseRejected, match="BF18"):
        record(repo, confirmed=False)
    assert repo.list_committee_sessions() == []


def test_session_requires_recorder(repo):
    with pytest.raises(PhaseRejected, match="recorded_by"):
        record(repo, recorded_by=" ")
    assert repo.list_committee_sessions() == []


def test_session_needs_one_known_lot(repo):
    with pytest.raises(ValidationError):
        session(lot_ids=[])
    with pytest.raises(PhaseRejected, match="lot inconnu : 99"):
        record(repo, lot_ids=["1", "2.1", "99"])                  # one unknown lot among several
    assert repo.list_committee_sessions() == []
    assert record(repo, lot_ids=["1"]).lot_ids == ["1"]           # one lot is enough


def test_session_number_unique_per_body(repo):
    record(repo, body="evaluation", number="2026/14")
    assert record(repo, body="board", number="2026/14").id == 2          # same number, other body
    with pytest.raises(PhaseRejected, match="déjà enregistrée"):
        record(repo, body="evaluation", number="2026/14", lot_ids=["2.1"])
    assert len(repo.list_committee_sessions()) == 2


def test_list_sessions_by_lot(repo):
    record(repo, number="1", lot_ids=["1"])
    record(repo, number="2", lot_ids=["1", "2.1"])
    record(repo, number="3", lot_ids=["2.2"])
    assert [s.number for s in service.list_committee_sessions("1", repo)] == ["1", "2"]
    assert [s.number for s in service.list_committee_sessions("2.1", repo)] == ["2"]
    assert [s.number for s in service.list_committee_sessions(None, repo)] == ["1", "2", "3"]
    assert service.list_committee_sessions("3", repo) == []


def test_session_held_on_as_of_boundary(repo):
    assert record(repo, number="1", held_on=AS_OF).held_on == AS_OF
    with pytest.raises(PhaseRejected, match="futur"):
        record(repo, number="2", held_on=day(1))


def test_session_body_and_note_limits(repo):
    with pytest.raises(ValidationError):
        session(body="parliament")
    assert record(repo, note="x" * 2000).note == "x" * 2000
    with pytest.raises(ValidationError):
        session(note="x" * 2001)


def test_session_audit_entry_is_confirmed_by_the_person(repo, trail):  # noqa: F811
    record(repo, lot_ids=["1", "2.1"], note="PV signé")
    [event] = trail
    assert (event.action, event.actor, event.target) == (
        "proc_contracts.committee_session_recorded", "u1", "committee:evaluation:2026/14")
    assert event.human_confirmed and event.details["lots"] == 2 and event.details["has_note"] is True
    assert "PV signé" not in event.model_dump_json()


def test_json_store_is_read_only_for_sessions():
    json_repo = JsonRepository()
    lot_id = json_repo.list_lots()[0].id
    with pytest.raises(ReadOnlyStore):
        service.record_committee_session(session(lot_ids=[lot_id]), AS_OF, json_repo)
    assert json_repo.list_committee_sessions() == []
