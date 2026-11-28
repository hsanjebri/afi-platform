"""The source check: every fact of a text must be a whole (role, display) fact of one source field. All sentences
here are invented."""

import pytest

from modules.grounding import contract
from modules.grounding.contract import SOURCE_PROBLEM_KINDS, extract_facts, source_problems

PLAIN = "Le ministère publie une circulaire sur la passation des marchés publics."
DATED = "article 12, publication le 03/04/2026"


def problems(text, *sources):
    return source_problems(text, list(sources))


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Publication d'un jour sur la commande publique.", "count_article"),
        ("صدر منشور بثلاثين", "number_word"),
        ("Publiée en févr.", "unsourced_date"),
        ("نشر بأكتوبر", "unsourced_date"),
    ],
)
def test_audit_cases_are_refused(text, kind):
    assert kind in problems(text, PLAIN)


def test_swapped_date_is_refused():
    assert "unsourced_date" in problems("le 04/03/2026", DATED)


def test_year_lifted_from_a_date_is_refused():
    assert problems("article 2026", DATED)
    assert "unsourced_article" in problems("article 2026", DATED)


def test_number_promoted_to_article_is_refused():
    assert "unsourced_article" in problems("Article 30.", "Article 5. Annexe 30.")


def test_elided_article_is_fused_with_its_number():
    source = "L'article 5 est cité. Annexe 30."
    assert problems("L'article 30.", source) == ["unsourced_article"]
    assert problems("L'article 5 est cité.", source) == []


def test_curly_apostrophe_elision_is_fused_with_its_number():
    source = "L\u2019article 5 est cité. Annexe 30."
    assert problems("L\u2019article 30.", source) == ["unsourced_article"]
    assert problems("L\u2019article 5", source) == []


@pytest.mark.parametrize("elided", ["d'article", "d\u2019article", "l'Article", "L\u2019ARTICLE"])
def test_other_elision_forms_are_fused_with_their_number(elided):
    source = f"Voir {elided} 5. Annexe 30."
    assert [(f.role, f.display) for f in extract_facts(f"Voir {elided} 30")] == [("article", f"{elided} 30")]
    assert problems(f"Voir {elided} 30.", source) == ["unsourced_article"]
    assert problems(f"Voir {elided} 5.", source) == []


def test_article_with_number_sign_is_one_fact():
    facts = extract_facts("Voir article n° 30 ici")
    assert [(f.role, f.display) for f in facts] == [("article", "article n° 30")]
    assert problems("article n° 30", "Voir n° 30") == ["unsourced_article"]
    assert problems("article n° 30", "Voir article n° 30 ici") == []


@pytest.mark.parametrize(
    ("source", "text"),
    [
        ("Écart -12", "Écart 12"),
        ("Écart 12", "Écart -12"),
        ("Écart 12", "Écart −12"),
        ("Écart 12", "Écart +12"),
        ("Écart –12", "Écart 12"),
    ],
)
def test_sign_is_part_of_the_number(source, text):
    assert problems(text, source) == ["unsourced_number"]


def test_sign_is_kept_when_verbatim():
    assert problems("Écart -12", "Écart -12") == []


def test_month_lifted_from_a_date_is_refused():
    assert problems("en mars", "le 3 mars 2026") == ["unsourced_date"]


def test_day_is_fused_with_its_month():
    source = "le 3 janvier et le 5 mars"
    assert problems("le 3 mars", source) == ["unsourced_date"]
    assert problems("le 5 mars", source) == []


def test_verbatim_facts_are_kept():
    assert problems("modifie article 12, publication le 03/04/2026", DATED) == []


def test_fact_from_another_field_does_not_fuse():
    assert problems("3 mars 2026", "3 mars", "2026") == ["unsourced_date"]


@pytest.mark.parametrize("link", ["https://portail.example/a", "www.exemple.tn", "exemple.tn"])
def test_link_is_refused_even_from_the_source(link):
    assert "link_in_text" in problems(f"Voir {link}", f"Voir {link}")


def test_bare_link_with_a_path_is_refused():
    assert "link_in_text" in problems("Consultez portail.example/avis.", PLAIN)
    assert "link_in_text" in problems("exemple.tn:8080/x", PLAIN)
    assert "link_in_text" not in problems("le 03/04/2026", "le 03/04/2026")


@pytest.mark.parametrize("text", ["Le délai est de sept jours.", "Il y a trois lots.", "صدر منشور بثلاثين"])
def test_number_word_is_refused_even_from_the_source(text):
    assert "number_word" in problems(text, text)


@pytest.mark.parametrize("text", ["lundi", "demain", "غدوة", "avant-hier", "aujourd'hui"])
def test_weekday_and_relative_day_are_dates(text):
    assert problems(f"Publié {text}.", PLAIN) == ["unsourced_date"]
    assert problems(f"Publié {text}.", f"Publié {text}.") == []


@pytest.mark.parametrize(
    ("text", "role"),
    [("بأكتوبر", "date"), ("وجانفي", "date"), ("d'octobre", "date"), ("l'article", "article")],
)
def test_proclitic_and_elision_forms_are_classed(text, role):
    facts = extract_facts(f"Voir {text} ici")
    assert [(f.role, f.display) for f in facts] == [(role, text)]


def test_months_joined_by_slash_are_refused():
    assert problems("Publiée en mai/juin.", PLAIN) == ["unsourced_date"]


@pytest.mark.parametrize("text", ["نشر وبأكتوبر", "وبالأكتوبر"])
def test_stacked_arabic_prefixes_are_stripped(text):
    assert problems(text, PLAIN) == ["unsourced_date"]


@pytest.mark.parametrize("text", ["نشر بأكتوبر، ", "صدر في أكتوبر؛ "])
def test_arabic_punctuation_is_stripped(text):
    assert problems(text, PLAIN) == ["unsourced_date"]


@pytest.mark.parametrize("text", ["Publié lundi-mardi", "Publié à mi-octobre"])
def test_hyphenated_month_is_refused(text):
    assert problems(text, PLAIN) == ["unsourced_date"]


@pytest.mark.parametrize("text", ["Le délai est de sept jours.", "Publication : sept.", "صدر يوم الأحد"])
def test_month_that_is_a_number_word_is_still_a_number(text):
    source = "Publication : sept. Rendez-vous le الأحد"
    assert "number_word" in problems(text, source)


def test_edge_punctuation_does_not_change_a_display():
    assert problems("Publié en octobre.", "Publication en octobre") == []
    assert problems("نشر في أكتوبر؛", "نشر في أكتوبر") == []
    assert problems("نشر في أكتوبر،", "نشر في أكتوبر") == []


def test_verbatim_month_from_the_source_is_kept():
    assert problems("Publiée en octobre", "Publication en octobre") == []


def test_unit_after_and_sign_before_a_sourced_number_are_refused():
    assert "unit_after_value" in problems("12 jours", "12")
    assert "sign_before_value" in problems("moins 12", "12")
    assert problems("le 12 ici", "12") == []


def test_invisible_and_percent_are_refused():
    assert "invisible_character" in problems("Le texte​ publié.", PLAIN)
    assert "invisible_character" in problems("Le texte‮ publié.", PLAIN)
    assert "percent_sign" in problems("Le taux ٪ est publié.", PLAIN)
    assert "percent_sign" in problems("Le taux % est publié.", PLAIN)
    assert problems("Le taux 5% est publié.", PLAIN) == ["unsourced_number"]


def test_invisible_inside_a_fact_is_refused():
    assert "invisible_character" in problems("article 1​2", "article 1​2")


def test_arabic_indic_digits_are_numbers():
    assert problems("الفصل ١٢", PLAIN) == ["unsourced_article"]
    assert problems("عدد ١٢", PLAIN) == ["unsourced_number"]
    assert problems("عدد ١٢", "عدد ١٢") == []


def test_kinds_are_exported():
    samples = [
        "Publication d'un jour", "صدر منشور بثلاثين", "Publiée en févr.", "le 04/03/2026", "article 2026",
        "Consultez portail.example/avis", "12 jours", "moins 12", "5% ٪", "x​y", "Écart -12", "غدوة",
    ]
    seen = set()
    for sample in samples:
        seen.update(problems(sample, DATED))
    assert seen
    assert seen <= set(SOURCE_PROBLEM_KINDS)
    assert {"link_in_text", "unsourced_number", "unsourced_date", "unsourced_article"} <= set(SOURCE_PROBLEM_KINDS)


def test_contract_exports_the_second_entry_point():
    assert contract.source_problems is source_problems
    assert contract.SourceFact is type(extract_facts("12")[0])


def test_extract_facts_displays_and_roles():
    text = "Le 3 mars 2026, L'article 30 n° 5 et 1er avril, art.12 sur exemple.tn et 12.5."
    got = [(f.role, f.display) for f in extract_facts(text)]
    assert got == [
        ("date", "3 mars 2026"),
        ("article", "L'article 30"),
        ("number", "5"),
        ("date", "1er avril"),
        ("article", "art.12"),
        ("link", "exemple.tn"),
        ("number", "12.5"),
    ]
