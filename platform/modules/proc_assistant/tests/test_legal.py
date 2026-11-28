"""Tests for the legal assistant entry-point (issue #158 + issue #49 skeleton).

Covers:
- Off-topic guard fires before search; no proc_legal.search call.
- In-scope questions reach the search layer.
- Abstain on no results.
- Unavailable on SearchUnavailable.
- Reply language matches the question or the override.
- No model is ever called (model_written always False).
- Refusal texts pass the grounding check.
"""
import pytest

from modules.proc_assistant import grounding, legal
from modules.proc_assistant.contract import LegalRequest
from modules.proc_legal import contract as proc_legal

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _stub_search(monkeypatch, hits=None, raise_exc=None):
    """Replace proc_legal.search with a spy."""
    calls = []

    def fake_search(query, k=5, language=None, text_id=None, all_versions=False):
        calls.append({"query": query, "language": language})
        if raise_exc is not None:
            raise raise_exc
        return hits if hits is not None else []

    monkeypatch.setattr(proc_legal, "search", fake_search)
    return calls


def _make_hit(text_id="decret_2014_1039", article="50", version="v1") -> proc_legal.LegalHit:
    from datetime import date
    return proc_legal.LegalHit(
        text_id=text_id,
        article=article,
        version=version,
        language="fr",
        label="legal",
        rank="decree",
        effective_date=date(2014, 10, 13),
        fictitious=True,
        heading=f"Article {article}",
        excerpt="Les seuils de la procédure simplifiée sont fixés par arrêté.",
        score=0.95,
    )


def ask(question, **kw):
    return legal.ask(LegalRequest(question=question, **kw))


# ---------------------------------------------------------------------------
# Off-topic guard — search must NOT be called
# ---------------------------------------------------------------------------

OFF_TOPIC_CASES = [
    "Peux-tu résoudre 2x + 5 = 15 ?",
    "Quelle est la météo à Tunis ?",
    "Donne-moi une recette de couscous.",
    "Écris-moi un poème sur le printemps.",
    "Quel est le résultat du match de foot ?",
    "هل يمكنك حل المعادلة x + 5 = 15 ؟",
    "ما هو طقس تونس غداً ؟",
    "Can you solve 2x + 5 = 15?",
    "What is the weather in Tunis?",
]


@pytest.mark.parametrize("question", OFF_TOPIC_CASES)
def test_off_topic_returns_out_of_scope(monkeypatch, question):
    search_calls = _stub_search(monkeypatch)
    reply = ask(question)
    assert reply.outcome == "out_of_scope"
    assert reply.model_written is False
    assert search_calls == [], f"search called for off-topic question: {question!r}"


@pytest.mark.parametrize("question", OFF_TOPIC_CASES)
def test_off_topic_refusal_passes_grounding_check(monkeypatch, question):
    _stub_search(monkeypatch)
    reply = ask(question)
    assert grounding.grounding_problems(reply.text, []) == []


def test_off_topic_arabic_uses_arabic_refusal(monkeypatch):
    _stub_search(monkeypatch)
    reply = ask("ما هو طقس تونس غداً ؟")
    assert reply.language == "ar"
    assert any("\u0600" <= ch <= "\u06ff" for ch in reply.text)


def test_off_topic_with_language_override(monkeypatch):
    _stub_search(monkeypatch)
    reply = ask("What is the weather in Tunis?", language="ar")
    assert reply.outcome == "out_of_scope"
    assert reply.language == "ar"


# ---------------------------------------------------------------------------
# In-scope questions — search IS called
# ---------------------------------------------------------------------------

IN_SCOPE_CASES = [
    "Quel article fixe le délai de 15 jours ?",
    "Quels sont les seuils de la procédure simplifiée selon l'article 50 ?",
    "Dans quel délai invite-t-on la commission d'ouverture des plis ?",
    "ما هي المادة التي تحدد أجل إيداع العروض ؟",
    "ما هو الأجل المحدد للجنة فتح الأظرفة ؟",
    "Calcule la pénalité pour 10 jours de retard sur un marché de 200 000 dinars.",
    "Combien de jours reste-t-il avant le J120 du marché 12 ?",
]


@pytest.mark.parametrize("question", IN_SCOPE_CASES)
def test_in_scope_calls_search(monkeypatch, question):
    search_calls = _stub_search(monkeypatch, hits=[])
    ask(question)
    assert search_calls, f"search not called for in-scope question: {question!r}"


# ---------------------------------------------------------------------------
# Abstain on no results
# ---------------------------------------------------------------------------

def test_abstain_when_no_hits(monkeypatch):
    _stub_search(monkeypatch, hits=[])
    reply = ask("Quel article fixe le délai de 15 jours ?")
    assert reply.outcome == "abstained"
    assert reply.model_written is False
    assert reply.citations == []
    assert grounding.grounding_problems(reply.text, []) == []


def test_abstain_arabic_when_no_hits(monkeypatch):
    _stub_search(monkeypatch, hits=[])
    reply = ask("ما هي المادة التي تحدد أجل إيداع العروض ؟")
    assert reply.outcome == "abstained"
    assert reply.language == "ar"


# ---------------------------------------------------------------------------
# Unavailable on SearchUnavailable
# ---------------------------------------------------------------------------

def test_unavailable_on_search_unavailable(monkeypatch):
    exc = proc_legal.SearchUnavailable("MemoryIndex")
    _stub_search(monkeypatch, raise_exc=exc)
    reply = ask("Quel article fixe le délai de 15 jours ?")
    assert reply.outcome == "unavailable"
    assert reply.model_written is False
    assert grounding.grounding_problems(reply.text, []) == []


def test_unavailable_on_unexpected_exception(monkeypatch):
    _stub_search(monkeypatch, raise_exc=RuntimeError("connection refused"))
    reply = ask("Quel article fixe le délai de 15 jours ?")
    assert reply.outcome == "unavailable"
    assert reply.model_written is False


# ---------------------------------------------------------------------------
# Cited outcome on hits
# ---------------------------------------------------------------------------

def test_cited_outcome_on_hits(monkeypatch):
    hit = _make_hit(article="50")
    _stub_search(monkeypatch, hits=[hit])
    reply = ask("Quels sont les seuils de la procédure simplifiée ?")
    assert reply.outcome == "cited"
    assert reply.model_written is False
    assert len(reply.citations) == 1
    assert reply.citations[0].article == "50"
    assert reply.citations[0].text_id == "decret_2014_1039"
    # The article text must appear in the reply
    assert hit.excerpt in reply.text


def test_cited_multiple_hits(monkeypatch):
    hits = [_make_hit(article=str(n)) for n in (50, 51, 53)]
    _stub_search(monkeypatch, hits=hits)
    reply = ask("Quels sont les délais du décret ?")
    assert reply.outcome == "cited"
    assert len(reply.citations) == 3


# ---------------------------------------------------------------------------
# model_written is always False
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("outcome_setup", [
    {"hits": []},
    {"hits": [_make_hit()]},
])
def test_model_written_is_always_false(monkeypatch, outcome_setup):
    _stub_search(monkeypatch, **outcome_setup)
    reply = ask("Quel article fixe le délai de 15 jours ?")
    assert reply.model_written is False


# ---------------------------------------------------------------------------
# Language handling
# ---------------------------------------------------------------------------

def test_french_question_uses_french_corpus(monkeypatch):
    search_calls = _stub_search(monkeypatch, hits=[])
    ask("Quel article fixe le délai de 15 jours ?")
    assert search_calls[0]["language"] == "fr"


def test_arabic_question_uses_arabic_corpus(monkeypatch):
    search_calls = _stub_search(monkeypatch, hits=[])
    ask("ما هي المادة التي تحدد أجل إيداع العروض ؟")
    assert search_calls[0]["language"] == "ar"


def test_tunisian_uses_arabic_corpus(monkeypatch):
    search_calls = _stub_search(monkeypatch, hits=[])
    ask("شنو المادة اللي تحدد أجل إيداع العروض؟")
    # Tunisian Arabic → reply_language aeb → corpus language ar
    assert search_calls[0]["language"] == "ar"


def test_language_override_respected(monkeypatch):
    search_calls = _stub_search(monkeypatch, hits=[])
    ask("Which article sets the deadline?", language="ar")
    assert search_calls[0]["language"] == "ar"
