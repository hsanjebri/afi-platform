import pytest

from modules.agent.contract import Fact
from modules.proc_assistant import grounding
from modules.proc_assistant.grounding import PROBLEM_KINDS, SEPARATORS, grounding_problems

F1 = "AO 901, lot 1 : risque 62 % (simulé)"
F2 = "AO 902, lot 2 : non calculable"
F3 = "Résumé : 2 lots à risque (simulé)"
AR1 = "AO 901، اللوت 1 : الخطر 62 % (محاكاة)"

ALL_SEPARATORS = [" ", " ", " ", "\n"]


def tool(display: str, index: int = 0) -> Fact:
    return Fact(token=f"⟦F{index + 1}⟧", display=display, kind="span", source="tool", tool="lots_at_risk")


def user(display: str, index: int = 0) -> Fact:
    return Fact(token=f"⟦F{index + 20}⟧", display=display, kind="number", source="user")


FACTS = [tool(F1, 1), tool(F2, 2), tool(F3, 3)]


def reply(prefix: str = "", middle: str = "\n", suffix: str = "") -> str:
    return f"{prefix}{F1}{middle}{F2}\n{F3}{suffix}"


def test_separators_cover_unicode_spaces_and_newline():
    assert {" ", " ", " ", "\n", "\t"} <= SEPARATORS
    assert grounding.SEPARATORS is SEPARATORS


def test_problem_kinds_are_the_twelve_documented_kinds():
    assert len(PROBLEM_KINDS) == len(set(PROBLEM_KINDS)) == 12


def test_clean_french_text_is_grounded():
    text = f"Voici la situation du portefeuille.\n{F3}\n{F1}\n{F2}\nLes lignes ci-dessus sont à relire."
    assert grounding_problems(text, FACTS) == []


def test_clean_arabic_text_is_grounded():
    facts = [tool(AR1, 1), tool(F3, 2)]
    text = f"هذه الوضعية الحالية.\n{F3}\n{AR1}\nالسطور أعلاه للمراجعة."
    assert grounding_problems(text, facts) == []


def test_fact_display_content_is_never_a_problem():
    # digits, a unit word and « constaté » inside a display are fine
    fact = tool("AO 5 : retard 3 jours, constaté", 1)
    assert grounding_problems("Situation :\nAO 5 : retard 3 jours, constaté\nFin.", [fact]) == []


def test_unmatched_digit_ascii():
    assert "unmatched_digit" in grounding_problems(reply("Total 12. "), FACTS)


def test_unmatched_digit_arabic_indic():
    assert "unmatched_digit" in grounding_problems(reply("المجموع ١٢. "), FACTS)


def test_unmatched_digit_superscript():
    assert "unmatched_digit" in grounding_problems(reply("Note²\n"), FACTS)


def test_digit_glued_to_fact_is_unmatched():
    # a display must be bounded by non letter/digit: the located span is not extended by a digit
    assert "unmatched_digit" in grounding_problems(reply("", "\n", " 5"), FACTS)


def test_user_number_in_reply_is_rejected():
    facts = FACTS + [user("777", 4)]
    assert grounding_problems(reply("Le marché 777 est bloqué.\n"), facts) == ["user_number_in_reply"]


def test_user_number_leftmost_longest_not_reported():
    facts = FACTS + [user("901", 4)]
    assert grounding_problems(reply(), facts) == []


def test_user_number_alone_after_tool_display_is_reported():
    facts = FACTS + [user("901", 4)]
    assert grounding_problems(reply("", "\n", ".\nAO 901 inconnu."), facts) == ["user_number_in_reply"]


def test_unknown_tender_number_repeated_with_invented_status_rejected():
    out = tool("AO 777 : marché introuvable", 1)
    facts = [out, user("777", 2)]
    assert grounding_problems("AO 777 : marché introuvable", facts) == []
    assert grounding_problems("AO 777 : marché introuvable\nLe marché 777 est bloqué.", facts) == [
        "user_number_in_reply"
    ]


@pytest.mark.parametrize("sep", ALL_SEPARATORS)
def test_unit_after_value(sep):
    assert grounding_problems(reply("", "\n", f"{sep}jours"), FACTS) == ["unit_after_value"]


@pytest.mark.parametrize("sep", ALL_SEPARATORS)
def test_unit_after_value_middle(sep):
    # a unit word that is also the single word between two values is both problems
    text = f"{F1}{sep}jours\n{F2}\n{F3}"
    assert grounding_problems(text, FACTS) == ["unit_after_value", "word_between_values"]


@pytest.mark.parametrize("sep", ALL_SEPARATORS)
def test_sign_before_value(sep):
    text = f"moins{sep}{F1}\n{F2}\n{F3}"
    assert grounding_problems(text, FACTS) == ["sign_before_value"]


@pytest.mark.parametrize("sep", ALL_SEPARATORS)
def test_word_between_values(sep):
    text = f"{F1}{sep}contre{sep}{F2}\n{F3}"
    assert grounding_problems(text, FACTS) == ["word_between_values"]


@pytest.mark.parametrize("sep", ALL_SEPARATORS)
def test_arabic_unit_with_proclitic_after_value(sep):
    assert grounding_problems(f"{F1}\n{F2}\n{F3}{sep}يوما", FACTS) == ["unit_after_value"]
    assert "unit_after_value" in grounding_problems(f"{F1}\n{F2}\n{F3}{sep}وبالمئة", FACTS)


def test_comma_between_value_and_unit_passes():
    assert grounding_problems(f"{F1}, jours\n{F2}\n{F3}", FACTS) == []


def test_unit_two_words_after_passes():
    assert grounding_problems(f"{F1} et jours\n{F2}\n{F3}", FACTS) == []


def test_moins_de_value_passes():
    assert grounding_problems(f"moins de {F1}\n{F2}\n{F3}", FACTS) == []


def test_two_values_with_comma_or_two_words_pass():
    assert grounding_problems(f"{F1}, {F2}\n{F3}", FACTS) == []
    assert grounding_problems(f"{F1} et puis {F2}\n{F3}", FACTS) == []


def test_word_with_punctuation_between_values_passes():
    assert grounding_problems(f"{F1} ; donc : {F2}\n{F3}", FACTS) == []


def test_number_word_after_and_before_a_span_is_found():
    assert grounding_problems(f"{F1}\n{F2}\n{F3}\nIl reste trois dossiers", FACTS) == ["number_word"]
    assert grounding_problems(f"trois\n{F1}\n{F2}\n{F3}", FACTS) == ["number_word"]
    assert grounding_problems(f"{F1}\n{F2}\n{F3} deux", FACTS) == ["number_word"]


def test_word_rules_do_not_read_inside_a_display():
    fact = tool("AO 9 : plusieurs relances, mesuré", 1)
    assert grounding_problems("Voici : AO 9 : plusieurs relances, mesuré", [fact]) == []


def test_vague_count_and_measured_outside_displays():
    assert "vague_quantity" in grounding_problems(reply("Plusieurs lots.\n"), FACTS)
    assert "count_article" in grounding_problems(reply("Un seul marché supplémentaire est bloqué.\n"), FACTS)
    assert "measured_claim" in grounding_problems(reply("Ce risque est mesuré.\n"), FACTS)


def test_un_seul_marche_supplementaire_is_rejected():
    assert grounding_problems(reply("Un seul marché supplémentaire est bloqué.\n"), FACTS) == ["count_article"]


def test_une_semaine_is_rejected():
    assert grounding_problems(reply("Délai restant : une semaine.\n"), FACTS) == ["count_article"]


def test_une_before_non_counted_noun_is_accepted():
    assert grounding_problems(reply("Voici une synthèse des marchés suivis.\n"), FACTS) == []


REVIEWER_SENTENCES = [
    "عدد الصفقات المعرضة للخطر مائتان",
    "ثلاثمائة",
    "يتطلب الإجراء يوما واحدا",
    "وبثلاثة",
]


@pytest.mark.parametrize("sentence", REVIEWER_SENTENCES)
def test_reviewer_examples_through_grounding(sentence):
    assert grounding_problems(f"{sentence}\n{F1}\n{F2}\n{F3}", FACTS) == ["number_word"]


def test_missing_tool_fact():
    text = f"{F1}\n{F3}"
    assert grounding_problems(text, FACTS) == ["missing_tool_fact"]


def test_summary_only_output_shown_is_grounded():
    assert grounding_problems(f"Portefeuille.\n{F3}", [tool(F3, 1)]) == []


def test_summary_missing_is_reported():
    assert grounding_problems("Portefeuille.", [tool(F3, 1)]) == ["missing_tool_fact"]


def test_user_fact_need_not_appear():
    assert grounding_problems(reply(), FACTS + [user("42", 9)]) == []


def test_display_must_be_bounded_by_non_letters():
    fact = tool("AO 9", 1)
    # "AO 9" glued to a following letter is not a located display
    assert "missing_tool_fact" in grounding_problems("AO 9x", [fact])
    assert "missing_tool_fact" in grounding_problems("xAO 9", [fact])
    assert grounding_problems("(AO 9)", [fact]) == []


def test_leftmost_longest_prefers_longer_display():
    short, long = tool("AO 5", 1), tool("AO 5, lot 2 : risque 40 % (simulé)", 2)
    assert grounding_problems("AO 5, lot 2 : risque 40 % (simulé)", [short, long]) == ["missing_tool_fact"]
    assert grounding_problems("AO 5, lot 2 : risque 40 % (simulé)\nAO 5", [short, long]) == []


def test_result_is_sorted_and_unique():
    text = reply("Plusieurs, plusieurs lots 5 et 6, trois, deux, mesuré.\n", "\n", "\njours")
    result = grounding_problems(text, FACTS)
    assert result == sorted(set(result))
    assert result == sorted(["measured_claim", "number_word", "unit_after_value", "unmatched_digit", "vague_quantity"])


def test_empty_inputs():
    assert grounding_problems("", []) == []
    assert grounding_problems("Bonjour.", []) == []
    assert grounding_problems("", [tool(F1, 1)]) == ["missing_tool_fact"]


def test_text_is_normalised_nfc():
    decomposed = "AO 9 : étape"
    fact = tool("AO 9 : étape", 1)
    assert grounding_problems(decomposed, [fact]) == []


@pytest.mark.parametrize("char", ["Ⅲ", "ⅲ", "Ⅻ", "ↀ", "〇", "〡"])
def test_roman_and_other_letter_numerals_are_unmatched_digits(char):
    assert "unmatched_digit" in grounding_problems(reply(f"Phase {char}. "), FACTS)


@pytest.mark.parametrize("char", ["３", "٣", "²", "½", "①"])
def test_every_numeric_category_is_an_unmatched_digit(char):
    assert "unmatched_digit" in grounding_problems(reply(f"Total {char}. "), FACTS)


@pytest.mark.parametrize("invisible", ["​", "­", "‍", "‌", "⁠", "﻿", "‎"])
def test_invisible_character_is_a_problem_of_its_own(invisible):
    assert "invisible_character" in grounding_problems(reply(f"Bon{invisible}jour. "), FACTS)


@pytest.mark.parametrize("invisible", ["​", "­", "‍", "‌"])
def test_number_word_split_by_invisible_character_is_found(invisible):
    problems = grounding_problems(reply(f"Il reste tr{invisible}ois jours. "), FACTS)
    assert "number_word" in problems
    assert "invisible_character" in problems
    ar = grounding_problems(reply(f"ثلا{invisible}ثة أيام. "), FACTS)
    assert "number_word" in ar


def test_invisible_character_inside_a_display_is_not_a_problem():
    fact = tool("AO 5​ : retard", 1)
    assert grounding_problems("Situation :\nAO 5​ : retard\nFin.", [fact]) == []


def test_invisible_character_hides_neither_unit_nor_vague_word():
    assert "unit_after_value" in grounding_problems(f"{F2} jo­urs\n{F1}\n{F3}", FACTS)
    assert "vague_quantity" in grounding_problems(reply("Plu​sieurs lots. "), FACTS)


@pytest.mark.parametrize("sign", ["%", "٪", "‰", "﹪", "％", "‱"])
def test_percent_and_per_mille_signs_are_rejected_in_every_script(sign):
    assert "percent_sign" in grounding_problems(reply(f"Environ {sign} des lots. "), FACTS)
    assert "percent_sign" in grounding_problems(reply(f"النسبة {sign}. "), FACTS)


def test_percent_sign_inside_a_display_is_not_a_problem():
    assert grounding_problems(f"Situation :\n{F1}\n{F2}\n{F3}", FACTS) == []
    assert grounding_problems(f"Situation :\n{AR1}", [tool(AR1, 1)]) == []


@pytest.mark.parametrize(
    "invisible",
    ["\x00", "\x07", "\x1b", "\x7f", "\x85"],  # control characters other than tab and newline
)
def test_control_characters_are_invisible_characters(invisible):
    problems = grounding_problems(reply(f"Il reste tr{invisible}ois jours. "), FACTS)
    assert "invisible_character" in problems
    assert "number_word" in problems


@pytest.mark.parametrize("selector", ["︀", "️", "\U000e0100", "\U000e01ef"])
def test_variation_selectors_are_invisible_characters(selector):
    problems = grounding_problems(reply(f"Il reste tr{selector}ois jours. "), FACTS)
    assert "invisible_character" in problems
    assert "number_word" in problems


def test_combining_grapheme_joiner_is_an_invisible_character():
    problems = grounding_problems(reply("Il reste tr͏ois jours. "), FACTS)
    assert {"invisible_character", "number_word"} <= set(problems)


@pytest.mark.parametrize("filler", ["ᅟ", "ᅠ", "ㅤ", "ﾠ", "឴", "឵", "᠋"])
def test_hangul_khmer_and_mongolian_fillers_are_invisible_characters(filler):
    problems = grounding_problems(reply(f"Il reste tr{filler}ois jours. "), FACTS)
    assert {"invisible_character", "number_word"} <= set(problems)


def test_tag_characters_and_unassigned_ignorables_are_invisible_characters():
    for ch in ("\U000e0041", "⁥", "￰"):
        problems = grounding_problems(reply(f"Il reste tr{ch}ois jours. "), FACTS)
        assert {"invisible_character", "number_word"} <= set(problems)


def test_arabic_harakat_and_ordinary_combining_marks_are_not_invisible():
    text = f"هَذِهِ الوَضْعِيَّةُ الحَالِيَّةُ.\n{F3}\n{AR1}\nالسُّطُورُ أَعْلَاهُ لِلْمُرَاجَعَةِ. Café résumé."
    assert grounding_problems(text, [tool(AR1, 1), tool(F3, 2)]) == []
