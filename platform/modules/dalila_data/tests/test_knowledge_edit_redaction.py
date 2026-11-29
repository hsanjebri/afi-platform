"""Personal data in an edit is refused, never redacted and saved; nothing reaches the store or the audit trail."""
import pytest

from modules.dalila_data import contract
from modules.dalila_data.tests.knowledge_edit_helpers import ACTOR, NOW, trail  # noqa: F401
from modules.dalila_data.tests.knowledge_helpers import FAKE_CIN, FAKE_EMAIL, FAKE_PHONE


@pytest.mark.parametrize("where", ["question", "answer", "keyword"])
@pytest.mark.parametrize("value", [FAKE_PHONE, FAKE_EMAIL, f"CIN {FAKE_CIN}"])
def test_personal_data_is_refused_in_every_field(trail, where, value):
    fields = {"question": "q", "answer": "a", "keywords": []}
    if where == "keyword":
        fields["keywords"] = [value]
    else:
        fields[where] = f"Appelez {value} pour confirmer"
    with pytest.raises(contract.KnowledgeEditRefused) as refused:
        contract.propose_knowledge_edit("1", fields["question"], fields["answer"], fields["keywords"],
                                        by=ACTOR, now=NOW)
    assert refused.value.reason == "personal_data"
    assert contract.list_knowledge_edits() == []
    assert trail.entries == {}


def test_the_refusal_does_not_carry_the_text(trail):
    with pytest.raises(contract.KnowledgeEditRefused) as refused:
        contract.propose_knowledge_edit("1", "q", f"tel {FAKE_PHONE}", [], by=ACTOR, now=NOW)
    assert FAKE_PHONE not in str(refused.value) and FAKE_PHONE not in repr(refused.value)


def test_a_redactor_failure_refuses_the_edit(trail, monkeypatch):
    from modules.dalila_data import knowledge_edit

    def boom(text, names=None):
        raise RuntimeError("guards down")

    monkeypatch.setattr(knowledge_edit.guards, "redact_personal_data", boom)
    with pytest.raises(contract.KnowledgeEditRefused) as refused:
        contract.propose_knowledge_edit("1", "q", "a", [], by=ACTOR, now=NOW)
    assert refused.value.reason == "personal_data"
    assert contract.list_knowledge_edits() == []


def test_clean_text_goes_through_unchanged(trail):
    edit = contract.propose_knowledge_edit("1", "Quelle surface ?", "Elle est de 500 m2.", ["surface"],
                                           by=ACTOR, now=NOW)
    assert (edit.question, edit.answer) == ("Quelle surface ?", "Elle est de 500 m2.")
