"""The code answer: header, summary and one bullet per line; rebuilt from tool facts."""
import pytest

from modules.agent.contract import Fact, alphabet_problems
from modules.proc_assistant import code_answer
from modules.grounding.contract import grounding_problems
from modules.proc_assistant.code_answer import HEADER_KEYS, TEXTS, output_from_facts, render
from modules.proc_assistant.tools import BriefingLine, BriefingOutput

OUTPUT = BriefingOutput(summary="2 marchés à risque sur 4 ouverts ; 1 lot non calculable.",
                        items=[BriefingLine(line="AO 3 : risque non calculable : données manquantes"),
                               BriefingLine(line="AO 1 : risque 62 % (simulé), étape bloquante : signature, "
                                                 "J120 le 2026-12-20")])


def fact(n, display, path, source="tool"):
    return Fact(token=f"⟦F{n}⟧", display=display, kind="identifier", source=source,
                tool="lots_at_risk" if source == "tool" else None, path=path if source == "tool" else None)


def test_every_text_has_three_languages():
    assert set(TEXTS) == {"fallback", "no_model", "rejected", "data_unavailable", "draft_prepared", "short_truncated"}
    for key, by_language in TEXTS.items():
        assert set(by_language) == {"fr", "ar", "en"}, key
        assert all(text.strip() for text in by_language.values()), key
    assert "pas de modèle local disponible" in TEXTS["no_model"]["fr"].lower()
    assert "projet à valider" in TEXTS["draft_prepared"]["fr"]
    assert "draft to be validated" in TEXTS["draft_prepared"]["en"]
    assert set(HEADER_KEYS) == {"fallback", "no_model", "rejected"}


@pytest.mark.parametrize("language", ["fr", "ar", "aeb", "en"])
@pytest.mark.parametrize("header_key", HEADER_KEYS)
def test_render_header_summary_and_bullets(language, header_key):
    text = render(OUTPUT, language, header_key)
    lines = text.split("\n")
    lang = {"fr": "fr", "en": "en"}.get(language, "ar")
    assert lines[0] == TEXTS[header_key][lang]
    assert lines[1] == OUTPUT.summary
    assert lines[2:] == [f"• {item.line}" for item in OUTPUT.items]


def test_every_english_text_is_grounded_and_in_the_alphabet():
    for key, by_language in TEXTS.items():
        # Skip "short_truncated" as it's a template that gets formatted at runtime with grounded values
        if key == "short_truncated":
            continue
        assert grounding_problems(by_language["en"], []) == [], key
        assert alphabet_problems(by_language["en"]) == [], key


def test_render_without_header_and_without_items():
    assert render(BriefingOutput(summary="0 marché à risque sur 0 ouverts.", items=[]), "fr", None) == \
        "0 marché à risque sur 0 ouverts."
    assert render(OUTPUT, "fr", None).split("\n")[0] == OUTPUT.summary


def test_render_contains_every_figure_of_the_output_and_nothing_else():
    text = render(OUTPUT, "fr", "rejected")
    assert text == "\n".join([TEXTS["rejected"]["fr"], OUTPUT.summary, *[f"• {i.line}" for i in OUTPUT.items]])


def test_output_from_facts_round_trips_in_token_order():
    facts = [fact(1, OUTPUT.summary, "summary"), fact(2, OUTPUT.items[0].line, "items.line"),
             fact(3, OUTPUT.items[1].line, "items.line")]
    assert output_from_facts(facts) == OUTPUT
    assert output_from_facts(list(reversed(facts))) == OUTPUT          # order comes from the tokens
    ten = [fact(k, f"AO {k} : risque non calculable : données manquantes", "items.line") for k in range(2, 13)]
    rebuilt = output_from_facts([fact(1, "s", "summary"), *reversed(ten)])
    assert [i.line for i in rebuilt.items] == [f.display for f in ten]      # F10 after F9, not after F1


def test_user_facts_and_other_paths_are_ignored():
    facts = [fact(1, "901", "", source="user"), fact(2, OUTPUT.summary, "summary"),
             fact(3, "ignored", "other.path"), fact(4, OUTPUT.items[0].line, "items.line"),
             fact(5, "999", "items.line", source="user")]
    out = output_from_facts(facts)
    assert out.summary == OUTPUT.summary and [i.line for i in out.items] == [OUTPUT.items[0].line]


def test_no_facts_gives_an_empty_output():
    assert output_from_facts([]) == BriefingOutput(summary="", items=[])
    assert code_answer.render(output_from_facts([]), "fr", None) == ""
