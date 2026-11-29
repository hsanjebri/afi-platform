"""« quels documents faut-il pour un lot ? » is answered from AFI's texts with citations, or says no source (#297)."""
import pytest

from modules.dalila_conversation import answers
from modules.dalila_conversation.tests.free_text_helpers import STEPS, ask, passage
from modules.dalila_semantic import contract as semantic

QUESTION = "quels documents faut-il pour un lot ?"


def _search(monkeypatch, result):
    seen = []

    def search(question, *, k=5):
        seen.append((question, k))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(answers.semantic, "search_knowledge", search)
    return seen


def _result(status, passages=()):
    return semantic.KnowledgeResult(status=status, passages=list(passages), reasons=[])


def test_citations_are_copied_from_the_passages(monkeypatch):
    seen = _search(monkeypatch, _result("ok", [passage(), passage(title="Cahier des charges", document_id="k/2",
                                                                    citation={"kind": "contractual"})]))
    reply, state = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert seen == [(QUESTION, 3)]
    assert (reply.outcome, reply.route, reply.model_written) == ("answered", "knowledge", False)
    first, second = reply.citations
    assert (first.document, first.page, first.version, first.rule_kind) == ("Guide de l'investisseur", 4, "2026-01",
                                                                            "internal")
    assert first.quote == "Le dossier comprend la demande et le plan."
    assert (second.document, second.page, second.version, second.rule_kind) == ("Cahier des charges", None, None,
                                                                                "contractual")
    assert "Le dossier comprend la demande et le plan." in reply.text and "Guide de l'investisseur" in reply.text
    assert state.last_route == "knowledge"


def test_an_unknown_rule_kind_is_internal_never_legal(monkeypatch):
    _search(monkeypatch, _result("ok", [passage(citation={"kind": "law"})]))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.citations[0].rule_kind == "internal"


def test_a_stale_citation_stays_marked_stale(monkeypatch):
    _search(monkeypatch, _result("ok", [passage(citation={"stale": True})]))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.citations[0].stale is True


@pytest.mark.parametrize("size, kept", [(299, 299), (300, 300), (301, 300)])
def test_quote_is_cut_at_the_citation_bound(monkeypatch, size, kept):
    _search(monkeypatch, _result("ok", [passage(excerpt="q" * size)]))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert len(reply.citations[0].quote) == kept


def test_empty_result_says_no_written_source(monkeypatch):
    _search(monkeypatch, _result("empty"))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert (reply.outcome, reply.citations) == ("no_source", [])
    assert "aucune source écrite" in reply.text


def test_unavailable_is_an_outage_not_no_source(monkeypatch):
    _search(monkeypatch, _result("unavailable"))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.outcome == "fallback" and "aucune source" not in reply.text
    _search(monkeypatch, RuntimeError("index down"))
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.outcome == "fallback"


@pytest.mark.parametrize("text", ["ما هي الوثائق المطلوبة لقسط ؟", "which documents are required for a lot?"])
def test_the_same_question_in_arabic_and_english(monkeypatch, text):
    _search(monkeypatch, _result("empty"))
    reply, _ = ask(text, state=STEPS["zone"])
    assert (reply.route, reply.outcome) == ("knowledge", "no_source")
