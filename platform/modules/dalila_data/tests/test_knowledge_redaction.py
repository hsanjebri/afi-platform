"""R2: every personal field kind is removed from each of question, answer and keywords; counts are summed by code."""
import pytest

from modules.dalila_data.knowledge import KnowledgeRow, build_export, classify, redact_row
from modules.dalila_data.knowledge_review import KnowledgeReview
from modules.dalila_data.tests.knowledge_helpers import (
    FAKE_CIN, FAKE_EMAIL, FAKE_PHONE, FAKE_RNE, FakeRedactor, real_redactor, review, row,
)

FIELDS = ("question", "answer", "keywords")
NO_REVIEW = KnowledgeReview(ruling=None, rows=[])


def _redacted(field: str, text: str, known: list[str] | None = None):
    base = {"question": "Q", "answer": "A", "keywords": "K"}
    base[field] = text
    knowledge = KnowledgeRow(id=1, question=base["question"], answer=base["answer"], keywords=base["keywords"],
                             lang="fr", active=True, updated_at=None)
    return redact_row(knowledge, known_names=known or [], redact=real_redactor(known))


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("kind,raw,marker", [
    ("phone", f"Appelez {FAKE_PHONE} pour info", FAKE_PHONE),
    ("cin", f"CIN {FAKE_CIN} du demandeur", FAKE_CIN),
    ("rne", f"RNE {FAKE_RNE} ok", FAKE_RNE),
    ("email", f"mail {FAKE_EMAIL} ici", FAKE_EMAIL),
    ("name", "Contact M. Karim demain", "Karim"),
    ("name", "اتصل بالسيد كريم غدا", "كريم"),
])
def test_personal_kind_removed(field, kind, raw, marker):
    out = _redacted(field, raw)
    text = getattr(out, field)
    assert marker not in text
    assert out.removed == {kind: 1}


@pytest.mark.parametrize("field", FIELDS)
def test_known_bare_name_removed(field):
    out = _redacted(field, "Le dossier de Karim Ben Ali est clos", known=["Karim Ben Ali"])
    assert "Karim" not in getattr(out, field) and "[NAME]" in getattr(out, field)
    assert out.removed == {"name": 1}


def test_unknown_bare_name_is_not_exported_without_review():
    """The documented limit of guards: a bare name nobody listed stays in the text. Only the review gate holds it."""
    knowledge = row(answer="Voir Karim Ben Ali pour la suite.")
    assert "Karim Ben Ali" in real_redactor()(knowledge.answer).text  # guards does not see it
    redacted = redact_row(knowledge, known_names=[], redact=real_redactor())
    assert "Karim Ben Ali" in redacted.answer and redacted.removed == {}
    export = build_export([knowledge], known_names=[], review=NO_REVIEW, import_run_id="run", redact=real_redactor())
    assert export.entries == [] and export.held == {"pending_review": 1}
    # an empty ruling file with other ids listed does not admit it either
    other = review((99, "0" * 64))
    assert build_export([knowledge], known_names=[], review=other, import_run_id="run",
                        redact=real_redactor()).entries == []


def test_removed_counts_summed_across_fields():
    knowledge = row(question=f"Appelez {FAKE_PHONE}", answer=f"CIN {FAKE_CIN} et mail {FAKE_EMAIL}",
                    keywords=f"tel {FAKE_PHONE}")
    out = redact_row(knowledge, known_names=[], redact=real_redactor())
    assert out.removed == {"phone": 2, "cin": 1, "email": 1}


def test_zero_counts_are_omitted():
    out = redact_row(row(), known_names=[], redact=FakeRedactor(removed={"phone": 0, "name": 0}))
    assert out.removed == {}


def test_null_or_blank_keywords_becomes_none():
    assert redact_row(row(keywords=None), known_names=[], redact=FakeRedactor()).keywords is None
    assert redact_row(row(keywords="   "), known_names=[], redact=FakeRedactor()).keywords is None
    assert redact_row(row(keywords="a"), known_names=[], redact=FakeRedactor()).keywords == "a"


def test_known_names_are_passed_to_every_field():
    redactor = FakeRedactor()
    redact_row(row(), known_names=["Foo"], redact=redactor)
    assert [names for _text, names in redactor.calls] == [["Foo"], ["Foo"], ["Foo"]]


def test_pending_listing_carries_redacted_text_only():
    knowledge = row(answer=f"Appelez {FAKE_PHONE}")
    result = classify([knowledge], known_names=[], review=NO_REVIEW, redact=real_redactor())
    assert FAKE_PHONE not in result.pending[0].answer and "[PHONE]" in result.pending[0].answer
    assert result.pending[0].removed == {"phone": 1}
