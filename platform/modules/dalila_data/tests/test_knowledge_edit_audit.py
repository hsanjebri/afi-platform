"""Every edit and undo writes one audit event with ids and lengths only; a failing trail is replayed, not lost."""
import pytest

from modules.dalila_data import contract
from modules.dalila_data.tests.knowledge_edit_helpers import ACTOR, LATER, NOW, trail  # noqa: F401

SECRET_Q = "Question très particulière XYZQ"
SECRET_A = "Réponse très particulière XYZA"


def test_propose_and_undo_write_events_without_text(trail):
    edit = contract.propose_knowledge_edit("1", SECRET_Q, SECRET_A, ["motcle"], by=ACTOR, now=NOW)
    contract.undo_knowledge_edit(edit.edit_id, by="boss", now=LATER)
    events = sorted(trail.entries.values(), key=lambda e: e.at)
    assert [e.action for e in events] == ["dalila_data.knowledge_edit.proposed", "dalila_data.knowledge_edit.undone"]
    assert [e.actor for e in events] == [ACTOR, "boss"]
    assert {e.actor_kind for e in events} == {"user"}
    assert {e.target for e in events} == {"knowledge:1"}
    assert events[0].details == {"edit_id": edit.edit_id, "question_chars": len(SECRET_Q),
                                 "answer_chars": len(SECRET_A), "keywords": 1}
    dump = " ".join(e.model_dump_json() for e in events)
    assert not any(word in dump for word in ("XYZQ", "XYZA", "motcle"))


def test_a_failing_trail_keeps_the_edit_and_the_next_call_replays_it(trail):
    trail.fail = True
    with pytest.raises(contract.KnowledgeEditAuditPending):
        contract.propose_knowledge_edit("1", "q", "a", [], by=ACTOR, now=NOW)
    assert len(contract.list_knowledge_edits()) == 1 and trail.entries == {}
    trail.fail = False
    second = contract.propose_knowledge_edit("3", "q", "a", [], by=ACTOR, now=LATER)
    assert len(trail.entries) == 2          # the pending one and the new one
    assert second.entry_id == "3"


def test_a_failing_trail_on_undo_keeps_the_undo(trail):
    edit = contract.propose_knowledge_edit("1", "q", "a", [], by=ACTOR, now=NOW)
    trail.fail = True
    with pytest.raises(contract.KnowledgeEditAuditPending):
        contract.undo_knowledge_edit(edit.edit_id, by=ACTOR, now=LATER)
    assert contract.list_knowledge_edits()[0].undone is True
