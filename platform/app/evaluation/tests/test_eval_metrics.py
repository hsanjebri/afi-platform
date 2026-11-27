from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace

import pytest

from app.evaluation.metrics import (
    accuracy,
    article_key,
    canonical,
    citation_match,
    facts_exact,
    format_percent,
    strict_equal,
    word_edits,
    word_error_rate,
)
from app.evaluation.normalize import fact_present


def cite(text_id, article, version=None):
    return SimpleNamespace(text_id=text_id, article=article, version=version)


def test_fact_boundary_120_not_in_1200():
    assert not fact_present("120", "le total est 1200")
    assert fact_present("120", "le total est 120.")


@pytest.mark.parametrize("answer", ["120.5", "120,5", "١٢٠٫٥", "-120", "−120", "1200"])
def test_numeric_fact_rejects_decimal_sign_and_longer_number(answer):
    assert not fact_present("120", answer)


@pytest.mark.parametrize("answer", ["120", "١٢٠", "prix : 120 TND"])
def test_numeric_fact_accepts_exact_number(answer):
    assert fact_present("120", answer)


def test_numeric_fact_12_not_in_120():
    assert not fact_present("12", "120")
    assert fact_present("12", "12")


@pytest.mark.parametrize("fact", ["", "   ", "...", "-"])
def test_fact_present_empty_fact_raises(fact):
    with pytest.raises(ValueError):
        fact_present(fact, "texte")


def test_fact_found_next_to_cjk_and_arabic_letters():
    assert fact_present("120", "地块120平方米")
    assert fact_present("120", "المساحة بـ120 متر")
    assert fact_present("مساحة", "المساحة 5 مساحة")  # whole-word not required for non-ASCII


def test_fact_id_with_hyphen_matches():
    assert fact_present("TEST-A-07", "voir le lot test-a-07, merci")
    assert not fact_present("TEST-A-07", "voir TEST-A-070")
    assert not fact_present("TEST-A-07", "xTEST-A-07")


def test_facts_exact_none_answer_false():
    assert facts_exact(["120"], None) is False


def test_facts_exact_empty_required_raises():
    with pytest.raises(ValueError):
        facts_exact([], "texte")


def test_facts_exact_all_required():
    assert facts_exact(["120", "TEST-A-07"], "TEST-A-07 : 120")
    assert not facts_exact(["120", "TEST-A-07"], "TEST-A-07 : 121")


def test_strict_equal_false_is_not_zero():
    assert not strict_equal(False, 0)
    assert not strict_equal(1, True)
    assert not strict_equal("0", 0)
    assert not strict_equal({"a": 0}, {"a": False})
    assert strict_equal({"a": [1, "x"]}, {"a": [1, "x"]})
    assert not strict_equal({"a": 1}, {"b": 1})
    assert not strict_equal([1, 2], [1, 2, 3])
    assert not strict_equal([1, 2], [2, 1])


def test_citation_other_text_same_article_fails():
    assert not citation_match("decret-a", "72", "v1", [cite("decret-b", "72", "v1")])
    assert citation_match("decret-a", "72", "v1", [cite("decret-a", "72", "v1")])


def test_citation_without_text_id_fails():
    assert not citation_match("decret-a", "72", None, [cite(None, "72")])
    assert not citation_match("decret-a", "72", None, [cite("", "72")])
    assert not citation_match("decret-a", "72", None, [])


def test_accuracy_empty_is_none():
    assert accuracy([]) is None


def test_accuracy_all_wrong_is_zero():
    assert accuracy([False, False]) == Fraction(0)


def test_accuracy_all_right_is_one():
    assert accuracy([True, True, True]) == Fraction(1)
    assert accuracy([True, False, False]) == Fraction(1, 3)


def test_article_key_variants():
    for s in ("Art. 72", "article 72", "الفصل ٧٢", "72", "فصل 72", "عدد 72"):
        assert article_key(s) == "72"
    assert article_key("72 bis") == "72 bis"


def test_citation_first_only_tie_rule():
    good, bad = cite("t", "72"), cite("t", "73")
    assert citation_match("t", "72", None, [good, bad])
    assert not citation_match("t", "72", None, [bad, good])


def test_citation_version_checked_only_when_expected():
    assert citation_match("t", "72", None, [cite("t", "72", "x")])
    assert citation_match("t", "72", None, [cite("t", "72", None)])
    assert citation_match("t", "72", "2014", [cite("t", "72", "2014")])
    assert not citation_match("t", "72", "2014", [cite("t", "72", "2020")])
    assert not citation_match("t", "72", "2014", [cite("t", "72", None)])


def test_wer_identical_zero():
    assert word_error_rate([("a b c", "a b c")]) == Fraction(0)


def test_wer_substitution_deletion_insertion():
    assert word_edits("a b c d", "a x c d e") == (2, 4)
    assert word_error_rate([("a b c d", "a x c d e")]) == Fraction(2, 4)
    assert word_edits("a b c", "a c") == (1, 3)
    assert word_edits("a", "a b c d") == (3, 1)
    assert word_error_rate([("a", "a b c d")]) == Fraction(3)


def test_wer_corpus_level_not_mean_of_items():
    pairs = [("a", "x"), ("a b c d e f g h i j", "a b c d e f g h i j")]
    assert word_error_rate(pairs) == Fraction(1, 11)


def test_wer_empty_sequence_none():
    assert word_error_rate([]) is None


def test_wer_zero_reference_words_raises():
    with pytest.raises(ValueError):
        word_error_rate([("", "")])


def test_wer_arabic_with_diacritics_equal_without():
    assert word_error_rate([("كَتَبَ الولدُ", "كتب الولد")]) == Fraction(0)


def test_format_percent_half_up():
    assert format_percent(Fraction(1, 16)) == "6,3 %"
    assert format_percent(Fraction(2, 3)) == "66,7 %"
    assert format_percent(Fraction(0)) == "0,0 %"
    assert format_percent(Fraction(1)) == "100,0 %"
    assert format_percent(None) == "—"


def test_canonical_date_decimal_nested_and_float_refused():
    assert canonical(date(2026, 1, 2)) == "2026-01-02"
    assert canonical(datetime(2026, 1, 2, 3, 4)) == "2026-01-02T03:04:00"
    assert canonical(Decimal("1200.000")) == "1200.000"
    assert canonical(Fraction(1, 3)) == "1/3"
    assert canonical({"a": [date(2026, 1, 2), Decimal("0.001")], "b": True, "c": None, "d": 3}) == {
        "a": ["2026-01-02", "0.001"],
        "b": True,
        "c": None,
        "d": 3,
    }
    assert canonical(True) is True
    with pytest.raises(TypeError):
        canonical(1.5)
    with pytest.raises(TypeError):
        canonical({"a": [0.1]})
