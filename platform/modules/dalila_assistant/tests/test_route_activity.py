"""Route `activity`: the five answers in code text, the query bounds, the zone requirement, citations and excerpts."""
import re

import pytest

from modules.dalila_activities.contract import (
    ActivityAnswer, Citation as ZoneCitation, Cues, Vocabulary, VocabularyEntry)
from modules.dalila_assistant.routes import definition
from modules.dalila_assistant.routes import activity as route_module
from modules.dalila_assistant.routes.base import AssistantState, RouteCall, RouteContext

ZONE = 12
LANGS = ("fr", "ar", "en", "de", "tr")
ARABIC = re.compile(r"[؀-ۿ]")


def zone_citation(quote="Les activités de menuiserie sont autorisées dans la zone.", page=3):
    return ZoneCitation(zone_document_id=1, document_id=2, file_name="cahier_zone_12.pdf", sha256="0" * 64,
                        page=page, quote=quote)


def vocabulary():
    entries = [VocabularyEntry(id="carpentry", label_fr="menuiserie", label_ar="نجارة", terms=["menuiserie"]),
               VocabularyEntry(id="painting", label_fr="peinture industrielle", label_ar="دهن صناعي",
                               terms=["peinture"])]
    return Vocabulary(status="active", version=1, fingerprint="f", specification_doc_types=["cahier"],
                      cues=Cues(forbidden=[], allowed=[], conditional=[], adjacency=[]), entries=entries)


@pytest.fixture
def tool(monkeypatch):
    """Replace the read-only tool; record its calls."""
    calls = []
    holder = {"answer": None}

    def fake_check(zone_code, activity):
        calls.append((zone_code, activity))
        return holder["answer"]

    monkeypatch.setattr(route_module, "check_activity", fake_check)
    monkeypatch.setattr(route_module, "load_vocabulary", vocabulary)
    holder["calls"] = calls
    return holder


def answer(kind, **fields):
    return ActivityAnswer(zone_code=ZONE, query=fields.pop("query", "menuiserie"), answer=kind, **fields)


def run(query="menuiserie", zone_code=ZONE, language="fr"):
    ctx = RouteContext(state=AssistantState(), language=language, script="arabic" if language == "ar" else "latin",
                       device_id="d" * 20)
    return definition("activity").run(RouteCall(route="activity", zone_code=zone_code, query=query), ctx)


def test_definition_is_code_only():
    route = definition("activity")
    assert route.name == "activity"
    assert route.model_words is False
    assert not re.search(r"\d", route.description_fr)
    assert set(route.prompt_hint) == set(LANGS)


def test_allowed_is_a_cited_ruling(tool):
    tool["answer"] = answer("allowed", activity_id="carpentry", citations=[zone_citation()])
    result = run()
    assert result.outcome == "code_answer"
    assert result.model_words is False
    assert set(result.code_text) == set(LANGS)
    assert "autorisée" in result.code_text["fr"] and "menuiserie" in result.code_text["fr"]
    assert "مسموح" in result.code_text["ar"] and "نجارة" in result.code_text["ar"]
    [citation] = result.citations
    assert citation.kind == "zone_document" and citation.label == "contractual"
    assert citation.document == "cahier_zone_12.pdf" and citation.page == 3
    assert citation.excerpt == zone_citation().quote
    assert result.focus.zone_code == ZONE
    assert tool["calls"] == [(ZONE, "menuiserie")]


def test_forbidden_is_a_cited_ruling(tool):
    tool["answer"] = answer("forbidden", activity_id="carpentry", citations=[zone_citation()])
    result = run()
    assert result.outcome == "code_answer"
    assert "interdite" in result.code_text["fr"]
    assert "ممنوع" in result.code_text["ar"]
    assert len(result.citations) == 1


def test_conditional_lists_the_conditions_as_items(tool):
    conditions = ["Traitement des rejets avant évacuation.", "Distance de cinquante mètres des habitations."]
    tool["answer"] = answer("conditional", activity_id="carpentry", conditions=conditions,
                            citations=[zone_citation()])
    result = run()
    assert result.outcome == "code_answer"
    assert [b.text for b in result.blocks] == conditions
    assert all(b.type == "item" for b in result.blocks)
    for lang in LANGS:
        assert all(c in result.code_text[lang] for c in conditions)


def test_unknown_with_candidates_lists_them(tool):
    tool["answer"] = answer("unknown", reason="ambiguous_activity", candidates=["carpentry", "painting"],
                            query="bois")
    result = run(query="bois", language="ar")
    assert result.outcome == "no_written_source"
    assert [b.text for b in result.blocks] == ["نجارة", "دهن صناعي"]
    assert "menuiserie" in result.code_text["fr"] and "peinture industrielle" in result.code_text["fr"]
    assert result.citations == []


def test_unknown_without_candidates_says_not_in_vocabulary(tool):
    tool["answer"] = answer("unknown", reason="activity_not_in_vocabulary", query="astronautique")
    result = run(query="astronautique")
    assert result.outcome == "no_written_source"
    assert "absente du vocabulaire" in result.code_text["fr"].lower()
    assert result.blocks == []


def test_not_confirmed_is_never_a_ruling(tool):
    # a stray row citation must not be shown as if it backed a ruling
    tool["answer"] = answer("not_confirmed", reason="zone_not_confirmed", citations=[zone_citation()])
    result = run()
    assert result.outcome == "no_written_source"
    fr, ar = result.code_text["fr"].lower(), result.code_text["ar"]
    assert "pas encore confirmé par l'afi" in fr
    for word in ("autoris", "interdit"):
        assert word not in fr
    for word in ("مسموح", "ممنوع"):
        assert word not in ar
    for lang in ("en", "de", "tr"):
        text = result.code_text[lang].lower()
        assert not any(w in text for w in ("allowed", "forbidden", "erlaubt", "verboten", "izin", "yasak"))
    assert result.citations == []
    assert result.blocks == []


@pytest.mark.parametrize("length, calls_tool", [(200, True), (201, False)])
def test_query_length_boundary(tool, length, calls_tool):
    tool["answer"] = answer("unknown", reason="activity_not_in_vocabulary", query="x" * min(length, 200))
    result = run(query="x" * length)
    assert bool(tool["calls"]) is calls_tool
    if not calls_tool:
        assert result.outcome == "needs_input"
        assert "nommez l'activité en quelques mots" in result.code_text["fr"].lower()
        assert ARABIC.search(result.code_text["ar"])


def test_quote_over_400_characters_is_truncated(tool):
    long_quote = "a" * 401
    tool["answer"] = answer("allowed", activity_id="carpentry", citations=[zone_citation(quote=long_quote)])
    [citation] = run().citations
    assert len(citation.excerpt) == 400
    assert citation.excerpt.endswith("…")
    assert citation.excerpt[:-1] == long_quote[:399]


def test_quote_of_400_characters_is_kept_whole(tool):
    quote = "b" * 400
    tool["answer"] = answer("allowed", activity_id="carpentry", citations=[zone_citation(quote=quote)])
    assert run().citations[0].excerpt == quote


def test_no_zone_gives_needs_input_without_calling_the_tool(tool):
    result = run(zone_code=None)
    assert result.outcome == "needs_input"
    assert tool["calls"] == []
    assert set(result.code_text) == set(LANGS)
    assert "zone" in result.code_text["fr"].lower()


def test_tool_failure_gives_unavailable(monkeypatch):
    def broken(zone_code, activity):
        raise RuntimeError("store down")

    monkeypatch.setattr(route_module, "check_activity", broken)
    result = run()
    assert result.outcome == "unavailable"
    assert result.citations == []
