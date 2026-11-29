from modules.proc_drafts import contract as drafts
from modules.proc_minutes import contract
from modules.proc_minutes.tests.minutes_helpers import PERSON, draft


def test_reject_records_nothing_and_marks_the_proposal(world):
    d = draft()
    after = contract.reject_proposed_step(d.id, 1, PERSON)
    assert [p["status"] for p in after.fields["proposed_steps"]] == ["proposed", "rejected"]
    assert after.fields["proposed_steps"][1]["decided_by"] == PERSON.name
    assert world.life.events == []


def test_a_rejected_step_cannot_be_confirmed_later(world):
    import pytest
    d = draft()
    contract.reject_proposed_step(d.id, 0, PERSON)
    with pytest.raises(drafts.DraftRejected):
        contract.confirm_proposed_step(d.id, 0, PERSON)
    assert world.life.events == []


def test_rejection_is_in_the_history(world):
    d = draft()
    contract.reject_proposed_step(d.id, 0, PERSON)
    assert "rejetée" in drafts.get_draft(d.id).history[-1].note
