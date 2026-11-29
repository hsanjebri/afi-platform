"""The gate on a model-worded answer (R2): a figure, a number word, an unsourced article or a link refuses the
draft, in French, Arabic and Arabizi; a clean draft, or one that only leaves a tool fact to the table, passes."""
import pytest

from modules.agent.contract import AgentReply, Fact
from modules.dalila_assistant import gate
from modules.dalila_assistant.models import Citation, Focus
from modules.dalila_assistant.routes.base import RouteResult

CODE_TEXT = {lang: "Réponse écrite par le code." for lang in ("fr", "ar", "en", "de", "tr")}
FACTS = [Fact(token="⟦F1⟧", display="5000", kind="number", source="tool", tool="zone_facts", path="area")]
CITATION = Citation(kind="zone_document", title="Fiche de la zone", excerpt="La zone est raccordée au réseau de gaz.",
                    label="contractual")


def reply(text: str, facts: list[Fact] = FACTS) -> AgentReply:
    return AgentReply(text=text, outcome="answered", route="zone_facts", facts=facts)


def result(citations: list[Citation] = [CITATION]) -> RouteResult:
    return RouteResult(code_text=dict(CODE_TEXT), citations=citations, model_words=True)


def problems(text: str, language: str, facts: list[Fact] = FACTS, citations: list[Citation] = [CITATION]):
    return gate.gate_problems(text, reply(text, facts), result(citations), language)


@pytest.mark.parametrize("text,language", [
    ("La zone compte 7000 lots disponibles.", "fr"),
    ("في المنطقة 7000 قطعة متاحة.", "ar"),
    ("fil zone fama 7000 lot mta7in.", "arabizi"),
])
def test_figure_absent_from_the_facts_is_refused(text, language):
    assert "unmatched_digit" in problems(text, language)


@pytest.mark.parametrize("text,language", [
    ("La zone compte trois lots libres.", "fr"),
    ("في المنطقة ثلاثة قطع متاحة.", "ar"),
    ("fil zone fama tletha lot.", "arabizi"),
])
def test_number_word_is_refused(text, language):
    assert "number_word" in problems(text, language)


def test_article_absent_from_the_sources_is_refused():
    assert "unsourced_article" in problems("Selon l'article 12 du décret, la zone est ouverte.", "fr")


def test_link_is_refused():
    assert "link_in_text" in problems("Consultez https://www.tunisieindustrie.nat.tn pour en savoir plus.", "fr")


@pytest.mark.parametrize("text,language", [
    ("Voici la zone demandée, raccordée au gaz et proche du port.", "fr"),
    ("هذه المنطقة المطلوبة، وهي قريبة من الميناء.", "ar"),
    ("hedhi el zone elli talabtha, qrib mel port.", "arabizi"),
])
def test_clean_draft_passes(text, language):
    assert problems(text, language) == []


def test_a_missing_tool_fact_alone_passes():
    text = "Voici la zone demandée ; le tableau donne sa superficie."
    from modules.grounding.contract import grounding_problems
    assert grounding_problems(text, FACTS, "fr") == ["missing_tool_fact"]   # the fact is left to the table
    assert problems(text, "fr") == []


def test_problems_are_sorted_and_unique():
    found = problems("Selon l'article 12, voir https://example.org : trois lots et 7000 m².", "fr")
    assert found == sorted(set(found))
    assert {"unsourced_article", "link_in_text", "number_word", "unmatched_digit"} <= set(found)


def test_sources_are_the_citation_excerpts_and_titles():
    cited = Citation(kind="catalogue", title="Code de l'investissement", excerpt="Avantage prévu par l'article 12.",
                     label="legal", article="12", version="2016")
    assert gate.citation_sources(result([cited])) == ["Avantage prévu par l'article 12. Code de l'investissement"]
    text = "Selon l'article 12, cet avantage existe."
    twelve = [Fact(token="⟦F1⟧", display="12", kind="number", source="tool", tool="incentives", path="article")]
    assert "unsourced_article" not in problems(text, "fr", twelve, [cited])
    assert "unsourced_article" in problems(text, "fr", twelve, [])


# ---- database lot ids: people read AFI's lot numbers ------------------------------------------------------------

def lot_result(lot_ids: list[int], numbers: list[str | None]):
    from modules.dalila_assistant.routes import place_fields as pf
    zone = pf.PlaceZone(code=7, sanitized=True, lot_count=3)
    lots = [pf.LotFactsOutput(lot=pf.PlaceLot(lot_number=n, area=None), zone=zone) for n in numbers]
    output = lots[0] if len(lots) == 1 else pf.LotComparisonOutput(lots=lots)
    return RouteResult(output=output, code_text=dict(CODE_TEXT), focus=Focus(zone_code=7, lot_ids=lot_ids),
                       model_words=True)


@pytest.mark.parametrize("text", ["Le lot 12 est raccordé au gaz.", "القطعة 12 قريبة من الميناء.",
                                  "el lot 12 9rib mel port."])
def test_a_database_lot_id_in_the_prose_is_refused(text):
    """Id 12 is AFI's lot « 05 »: prose naming « 12 » would show a person the database id."""
    found = gate.gate_problems(text, reply(text, []), lot_result([12], ["05"]), "fr")
    assert gate.DATABASE_LOT_ID in found


def test_the_lot_number_in_the_prose_is_not_a_database_id():
    assert not gate.writes_database_lot_id("Le lot 05 est raccordé au gaz.", lot_result([12], ["05"]))
    assert not gate.writes_database_lot_id("Les lots 05 et B7 sont proches.", lot_result([12, 9], ["05", "B7"]))
    assert gate.writes_database_lot_id("Les lots 05 et 9 sont proches.", lot_result([12, 9], ["05", "B7"]))


def test_an_id_equal_to_its_lot_number_is_not_refused():
    assert not gate.writes_database_lot_id("Le lot 5 est raccordé au gaz.", lot_result([5], ["05"]))
