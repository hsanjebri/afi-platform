import pytest

from modules.proc_legal.articles import fold_line, normalize_article_key, split_articles
from modules.proc_legal.contract import SourceRefused

VALID = [
    ("Article premier", "1"), ("1er", "1"), ("الفصل الأول", "1"), ("٥٠", "50"), ("۵۰", "50"),
    ("50bis", "50 bis"), ("50 BIS", "50 bis"), ("الفصل 50 مكرر", "50 bis"), ("050", "50"), ("3.2", "3.2"),
    ("Art. 7", "7"), ("9999", "9999"), ("12 ثالثا", "12 ter"), ("5 quinquies", "5 quinquies"), ("50 sexdecies", "50 sexdecies"),
]
INVALID = ["0", "10000", "", "abc", "50 novodecies", "5 bis ter", "1.2.3.4.5", "-3"]


@pytest.mark.parametrize("raw,expected", VALID)
def test_key_normalisation_table(raw, expected):
    assert normalize_article_key(raw) == expected
    assert normalize_article_key(expected) == expected  # idempotent


@pytest.mark.parametrize("raw", INVALID)
def test_key_normalisation_rejects(raw):
    assert normalize_article_key(raw) is None


def test_fold_line_removes_tatweel_harakat_and_maps_digits():
    assert fold_line("الفـصل ٥٠") == "الفصل 50"
    assert fold_line("الفَصْل") == "الفصل"


def split(body, language="fr"):
    return split_articles(body, language)


def test_split_french_headings():
    body = (
        "Article premier\nPremier texte.\n"
        "Article 2 - Deuxième texte.\n"
        "ARTICLE 3 — Troisième texte.\n"
        "Art. 4. Quatrième texte.\n"
        "Article 5: Cinquième texte.\n"
        "Article 6 (nouveau)\nSixième texte.\n"
        "Article 7 bis - Septième bis.\n"
    )
    articles, preamble = split(body)
    assert [a.key for a in articles] == ["1", "2", "3", "4", "5", "6", "7 bis"]
    assert [a.text for a in articles] == [
        "Premier texte.", "Deuxième texte.", "Troisième texte.", "Quatrième texte.", "Cinquième texte.",
        "Sixième texte.", "Septième bis.",
    ]
    assert articles[5].heading == "Article 6 (nouveau)"
    assert articles[1].heading == "Article 2"
    assert articles[3].heading == "Art. 4"
    assert preamble == 0


def test_split_arabic_headings():
    body = "الفصل الأول\nنص أول.\nالفـصل ٢ - نص ثان.\nالفصل ۵۰ (جديد)\nنص ثالث.\nالفصل ٥٠ مكرر: نص رابع.\n"
    articles, _ = split(body, "ar")
    assert [a.key for a in articles] == ["1", "2", "50", "50 bis"]
    assert [a.text for a in articles] == ["نص أول.", "نص ثان.", "نص ثالث.", "نص رابع."]
    assert articles[1].heading == "الفـصل ٢"  # stored verbatim, tatweel kept
    assert articles[2].heading == "الفصل ۵۰ (جديد)"


def test_body_is_verbatim():
    body = "Article 1\n  Ligne un, «guillemets»;\n\nligne trois : x.\n\n\nArticle 2\nAutre.\n"
    articles, _ = split(body)
    assert articles[0].text == "Ligne un, «guillemets»;\n\nligne trois : x."
    assert articles[1].text == "Autre."


def test_crlf_in_body_is_lf():
    articles, _ = split("Article 1\r\nUn\r\nDeux\r\n")
    assert articles[0].text == "Un\nDeux"


def test_heading_must_end_or_separate():
    with pytest.raises(SourceRefused) as error:
        split("Article 1\nUn.\nArticle 50 du présent décret fictif\nsuite")
    assert error.value.reason == "ambiguous_heading"
    assert error.value.line == 3
    assert "décret" not in str(error.value)


@pytest.mark.parametrize("bad,language", [
    ("Article 5 du présent texte", "fr"), ("Article 5bis", "fr"), ("Article 10000", "fr"),
    ("Article 5 -texte", "fr"), ("Article 5.2", "fr"), ("Art. 5 bisous", "fr"), ("Article 0", "fr"),
    ("الفصل ٥ من هذا النص", "ar"), ("الفصل 5.2", "ar"),
])
def test_ambiguous_heading_refuses_split(bad, language):
    first = "Article 1\nUn.\n" if language == "fr" else "الفصل 1\nنص.\n"
    with pytest.raises(SourceRefused) as error:
        split(first + bad + "\nsuite\n", language)
    assert error.value.reason == "ambiguous_heading"
    assert error.value.line == 3


def test_reference_inside_line_is_not_a_heading():
    articles, _ = split("Article 1\nConformément à l'article 5 du texte, voir aussi Article 7.\nFin.")
    assert len(articles) == 1
    assert articles[0].text == "Conformément à l'article 5 du texte, voir aussi Article 7.\nFin."


def test_articles_plural_is_not_a_heading():
    articles, _ = split("Article 1\nUn.\nArticles 5 et 6 s'appliquent ici.\n")
    assert len(articles) == 1
    assert "Articles 5 et 6" in articles[0].text


def test_preamble_is_counted_not_kept():
    articles, preamble = split("Titre fictif\nVisa un\nArticle 1\nUn.\n")
    assert preamble == len("Titre fictif\nVisa un")
    assert len(articles) == 1 and "Titre" not in articles[0].text


def test_duplicate_key_refused():
    with pytest.raises(SourceRefused) as error:
        split("Article 1\nUn.\nArticle 01 bis\nx\nArticle premier\nDeux.\n")
    assert (error.value.reason, error.value.key, error.value.line) == ("duplicate_article", "1", 5)


def test_no_heading_refused():
    with pytest.raises(SourceRefused) as error:
        split("Juste du texte fictif.\nSans article.")
    assert error.value.reason == "no_article"


def test_empty_body_only_when_abrogated():
    articles, _ = split("Article 1 (abrogé)\nArticle 2\nDeux.\n")
    assert articles[0].text == "" and articles[0].key == "1"
    with pytest.raises(SourceRefused) as error:
        split("Article 1\nArticle 2\nDeux.\n")
    assert (error.value.reason, error.value.key, error.value.line) == ("empty_article", "1", 1)
    articles, _ = split("الفصل 1 (ملغى)\nالفصل 2\nنص.\n", "ar")
    assert articles[0].text == ""


@pytest.mark.parametrize("bad,language", [
    ("Article deuxième", "fr"), ("Article deuxieme - texte", "fr"), ("ARTICLE Second", "fr"),
    ("Art. troisième", "fr"), ("Article vingtième", "fr"), ("Article cinquième du texte", "fr"),
    ("الفصل الثاني", "ar"), ("الفصل الخامس - نص", "ar"), ("الفـصل العشرون", "ar"),
    ("الفصل الثاني عشر", "ar"),
])
def test_written_ordinal_heading_is_refused_not_merged(bad, language):
    first = "Article 1\nUn.\n" if language == "fr" else "الفصل 1\nنص.\n"
    with pytest.raises(SourceRefused) as error:
        split(first + bad + "\nsuite\n", language)
    assert (error.value.reason, error.value.line) == ("ambiguous_heading", 3)


def test_ordinal_word_away_from_line_start_is_not_refused():
    articles, _ = split("Article 1\nVoir la deuxième phrase de l'article précédent, le cinquième jour.\nFin.")
    assert len(articles) == 1
    articles, _ = split("الفصل 1\nانظر الفصل الثاني من النص الآخر.\n", "ar")
    assert len(articles) == 1


FIRST = {"fr": "Article 1\nUn.\n", "ar": "الفصل 1\nنص.\n"}
ZW, BOM = "​", "﻿"
AUDITED_FORMS = [
    ("  Article 2 - b", "fr"), ("\tArticle 2 - b", "fr"), ("Article deux", "fr"), ("Article trois", "fr"),
    ("Art 2", "fr"), ("Article N° 2", "fr"), ("**Article 2**", "fr"), ("# Article 2", "fr"), ("- Article 2", "fr"),
    ("Article" + ZW + " 2", "fr"), ("Article " + ZW + "2", "fr"), ("Article" + BOM + "2", "fr"),
    ("Article " + BOM + "2 - b", "fr"), ("Art" + ZW + "icle 2", "fr"), ("Article 2" + ZW, "fr"),
    ("Article 2 -" + ZW + " b", "fr"), ("Article5", "fr"), ("Art.2bis", "fr"),
    ("  الفصل 2 - ب", "ar"), ("الفصل الخمسون", "ar"), ("الفصل الثلاثون", "ar"), ("الفصل الواحد والخمسون", "ar"),
    ("الفصل المائة", "ar"), ("الفصل ثان", "ar"), ("الفصل٢", "ar"), ("**الفصل 2**", "ar"),
    ("الفصل" + ZW + " 2", "ar"), ("الفصل " + BOM + "2", "ar"), ("الفـصل الثلاثون", "ar"),
]


@pytest.mark.parametrize("form,language", AUDITED_FORMS)
def test_candidate_heading_is_refused_never_merged(form, language):
    with pytest.raises(SourceRefused) as error:
        split(FIRST[language] + form + "\nsuite\n", language)
    assert (error.value.reason, error.value.line) == ("ambiguous_heading", 3)


def test_clean_heading_is_still_accepted_and_stored_verbatim():
    articles, _ = split("Article 1\nUn.\nArticle 2 - Deux.\n")
    assert [a.key for a in articles] == ["1", "2"] and articles[1].heading == "Article 2"
    articles, _ = split("الفصل 1\nنص.\nالفـصل ٢ - ثان.\n", "ar")
    assert articles[1].heading == "الفـصل ٢" and articles[1].text == "ثان."


_FR_UNITS = ["deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf"]
_FR_TEENS = ["dix", "onze", "douze", "treize", "quatorze", "quinze", "seize", "dix-sept", "dix-huit", "dix-neuf"]
_FR_TENS = ["vingt", "trente", "quarante", "cinquante", "soixante"]
_FR_ORD_STEM = {"deux": "deux", "trois": "troi", "quatre": "quatr", "cinq": "cinqu", "six": "six", "sept": "sept",
                "huit": "huit", "neuf": "neuv", "dix": "dix", "onze": "onz", "douze": "douz", "treize": "treiz",
                "quatorze": "quatorz", "quinze": "quinz", "seize": "seiz", "vingt": "vingt"}


def french_cardinals():
    words = list(_FR_UNITS) + list(_FR_TEENS)
    for tens in _FR_TENS:
        words.append(tens)
        words.append(f"{tens} et un")
        words += [f"{tens}-{u}" for u in _FR_UNITS]
    words += ["soixante-dix", "soixante et onze"] + [f"soixante-{t}" for t in _FR_TEENS[1:]]
    words += ["quatre-vingts", "quatre-vingt-un"] + [f"quatre-vingt-{u}" for u in _FR_UNITS]
    words += ["quatre-vingt-dix"] + [f"quatre-vingt-{t}" for t in _FR_TEENS[1:]]
    return words


def french_ordinals():
    return [word + "ième" for word in french_cardinals()] + ["second", "seconde", "deuxieme", "troisieme"]


_AR_UNIT_ORD = ["الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع"]
_AR_UNIT_CARD = ["الواحد", "الاثنان", "الثلاثة", "الأربعة", "الخمسة", "الستة", "السبعة", "الثمانية", "التسعة"]
_AR_TENS = ["العشرون", "الثلاثون", "الأربعون", "الخمسون", "الستون", "السبعون", "الثمانون", "التسعون"]


def arabic_words():
    words = ["ثان", "ثانٍ", "المائة", "العاشر", "الحادي عشر", "الثاني عشر", "الثالث عشر"] + _AR_TENS
    words += [f"{u} عشر" for u in _AR_UNIT_ORD]
    words += [f"{u} و{t}" for u in _AR_UNIT_ORD + _AR_UNIT_CARD for t in _AR_TENS]
    words += [f"{u} و{t}" for u in ["الحادي"] for t in _AR_TENS]
    return words


def test_every_written_number_heading_is_refused_never_merged():
    cases = [(f"Article {w}", "fr") for w in french_cardinals() + french_ordinals()]
    cases += [(f"ARTICLE {w} - texte", "fr") for w in french_cardinals()]
    cases += [(f"الفصل {w}", "ar") for w in arabic_words()] + [(f"الفصل {w} - نص", "ar") for w in arabic_words()]
    assert len(cases) > 400
    for heading, language in cases:
        with pytest.raises(SourceRefused) as error:
            split(FIRST[language] + heading + "\nsuite\n", language)
        assert (error.value.reason, error.value.line) == ("ambiguous_heading", 3), heading


CANDIDATE_LINES = {
    "fr": [form for form, language in AUDITED_FORMS if language == "fr"]
    + ["Article 5 du présent décret s'applique", "ARTICLE DEUX", "Art. deuxième", "Article second",
       "Art", "Article", "Article 2bis", "article 02 -", "Article 3.1", "Article vingt et un", "Article 2 (nouveau) x"],
    "ar": [form for form, language in AUDITED_FORMS if language == "ar"]
    + ["الفصل ٥ من هذا النص", "الفصل", "الفصل الثاني", "الفصل 2bis", "الفصل ثلاثة"],
}


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("n", [1, 2, 4])
def test_one_candidate_line_never_reduces_the_article_count(language, n):
    word = "Article" if language == "fr" else "الفصل"
    headings = [f"{word} {i + 1}\nTexte {i + 1}." for i in range(n)]
    for gap in range(1, n + 1):
        for line in CANDIDATE_LINES[language]:
            body = "\n".join(headings[:gap] + [line] + headings[gap:]) + "\n"
            try:
                articles, _ = split(body, language)
            except SourceRefused:
                continue
            assert len(articles) >= n, (line, gap)
            assert len(articles) == n + 1, (line, gap)  # not refused means it was read as a clean heading, never merged


@pytest.mark.parametrize("line,language", [
    ("Articles 5 et 6 s'appliquent ici.", "fr"), ("articulation des phases", "fr"), ("Artisan agréé fictif", "fr"),
    ("L'article 5 s'applique.", "fr"), ("Voir l'Article 7 ci-dessus.", "fr"), ("Les parties, Art. 4 du texte.", "fr"),
    ("Chapitre 2 - fictif", "fr"), ("Section 3", "fr"), ("Le présent texte précise.", "fr"), ("  Texte indenté.", "fr"),
    ("الفصلية الأولى", "ar"), ("انظر الفصل 5 من النص.", "ar"), ("الباب الثاني", "ar"), ("نص عادي هنا.", "ar"),
])
def test_ordinary_lines_are_not_refused(line, language):
    articles, _ = split(FIRST[language] + line + "\nFin.\n", language)
    assert len(articles) == 1 and line in articles[0].text
