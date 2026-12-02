"""BF18: a draft records nothing; only a named person's confirmation records one event with confirmed=True."""
import pytest

from modules.proc_contracts import contract as contracts
from modules.proc_drafts import contract as drafts
from modules.proc_minutes import contract
from modules.proc_minutes.tests.minutes_helpers import PERSON, draft


def test_drafting_records_no_event(world):
    d = draft()
    assert d.status == "pending" and d.label == "projet à valider"
    assert world.life.events == []


def test_validating_the_draft_records_nothing(world):
    d = draft()
    drafts.validate_draft(d.id, PERSON)
    assert world.life.events == []


def test_confirm_records_one_confirmed_event_by_that_person(world):
    d = draft()
    recorded = contract.confirm_proposed_step(d.id, 0, PERSON)
    [event] = world.life.events
    assert (event.lot_id, event.step, event.on.isoformat(), event.confirmed, event.recorded_by) == (
        "12", "evaluation_report", "2026-11-25", True, PERSON.name)
    assert recorded.step == "evaluation_report"
    after = drafts.get_draft(d.id).draft.fields["proposed_steps"]
    assert [p["status"] for p in after] == ["confirmed", "proposed"]      # the other stays open


def test_event_note_holds_no_transcript_text(world):
    d = draft()
    contract.confirm_proposed_step(d.id, 0, PERSON)
    assert "rapport" not in world.life.events[0].note.lower()


def test_a_step_is_confirmed_once(world):
    d = draft()
    contract.confirm_proposed_step(d.id, 0, PERSON)
    with pytest.raises(drafts.DraftRejected):
        contract.confirm_proposed_step(d.id, 0, PERSON)
    assert len(world.life.events) == 1


def test_refused_event_leaves_the_proposal_open(world, monkeypatch):
    def refuse(event, **_kw):
        raise contracts.EventRejected("lot inconnu")

    monkeypatch.setattr(contracts, "record_event", refuse)
    d = draft()
    with pytest.raises(contracts.EventRejected):
        contract.confirm_proposed_step(d.id, 0, PERSON)
    assert drafts.get_draft(d.id).draft.fields["proposed_steps"][0]["status"] == "proposed"


def test_unknown_index_and_decided_draft_are_refused(world):
    d = draft()
    with pytest.raises(drafts.DraftRejected):
        contract.confirm_proposed_step(d.id, 5, PERSON)
    drafts.discard_draft(d.id, PERSON)
    with pytest.raises(drafts.DraftRejected):
        contract.confirm_proposed_step(d.id, 0, PERSON)
    assert world.life.events == []


def test_another_kind_of_draft_is_not_a_minutes_draft(world):
    other = drafts.create_draft("dg_synthesis", "x", "DG", {k: None for k in drafts.REQUIRED_FIELDS["dg_synthesis"]})
    with pytest.raises(drafts.DraftRejected):
        contract.confirm_proposed_step(other.id, 0, PERSON)
