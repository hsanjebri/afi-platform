"""Every sentence, step and document carries its label; a legal statement is cited with article and version, or says
that it is to be confirmed."""
import pytest

from modules.proc_preparation.contract import prepare
from modules.proc_preparation.tests.preparation_helpers import JURY_AR, confirmed_catalogue, full_input

LABELS = {"legal", "contractual", "internal", "recommendation"}


def check_labels(answer):
    assert answer.outcome == "prepared" and answer.sentences
    for sentence in answer.sentences:
        assert sentence.label in LABELS and sentence.text.strip()
    for step in answer.steps:
        assert step.label in LABELS
    for item in answer.documents:
        assert item.label in LABELS
    cited = {(c.rule_id, c.article) for c in answer.citations}
    for sentence in answer.sentences:
        if sentence.label == "legal" and "to_confirm" not in sentence.flags:
            assert sentence.rule_id is None or any(r == sentence.rule_id for r, _ in cited)
            assert any(c.article and c.version for c in answer.citations)
    for citation in answer.citations:
        assert citation.article and citation.label in LABELS
        if citation.rule_status == "active":
            assert citation.version


@pytest.mark.parametrize("language", ["fr", "ar", "en"])
def test_labels_with_todays_catalogue(language):
    check_labels(prepare(full_input(language=language)))


@pytest.mark.parametrize("language", ["fr", "ar"])
def test_labels_with_a_confirmed_catalogue(language, tmp_path, monkeypatch):
    with confirmed_catalogue(tmp_path, monkeypatch, lower_inclusive=True, upper_inclusive=False):
        answer = prepare(full_input(language=language))
        check_labels(answer)
        assert {s.label for s in answer.sentences} >= {"legal", "internal", "recommendation"}


def test_a_legal_sentence_of_todays_catalogue_says_to_confirm():
    answer = prepare(full_input())
    legal = [s for s in answer.sentences if s.label == "legal"]
    assert legal and all("to_confirm" in s.flags for s in legal)


def test_the_closing_sentences_are_recommendations_and_say_a_person_decides():
    answer = prepare(full_input())
    closing = [s for s in answer.sentences if s.kind == "closing"]
    assert {s.label for s in closing} == {"recommendation"}
    assert closing[-1].text == "Rassed prépare ; le lancement, la publication et l'attribution sont des décisions humaines."


def test_arabic_walk_is_prepared_with_arabic_sentences():
    answer = prepare(full_input(question=JURY_AR, language="ar"))
    check_labels(answer)
    own = [s for s in answer.sentences if s.kind in ("plan_check", "closing")]
    assert own and all(any("؀" <= c <= "ۿ" for c in s.text) for s in own)
