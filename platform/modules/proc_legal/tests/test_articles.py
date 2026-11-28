import pytest

from modules.proc_legal.articles import fold_line, normalize_article_key, split_articles
from modules.proc_legal.contract import SourceRefused

VALID = [
    ("Article premier", "1"), ("1er", "1"), ("الفصل الأول", "1"), ("٥٠", "50"), ("۵۰", "50"),
    ("50bis", "50 bis"), ("50 BIS", "50 bis"), ("الفصل 50 مكرر", "50 bis"), ("050", "50"), ("3.2", "3.2"),
    ("Art. 7", "7"), ("9999", "9999"), ("12 ثالثا", "12 ter"), ("5 quinquies", "5 quinquies"),
]
INVALID = ["0", "10000", "", "abc", "50 sexdecies", "5 bis ter", "1.2.3.4.5", "-3"]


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
