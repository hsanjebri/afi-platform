import pytest

from app.evaluation.normalize import is_numeric_fact, normalize_text, numeric_tokens


def test_rtl_marks_and_zero_width_removed():
    s = "‏abc​‪def⁦g⁩﻿h؜"
    assert normalize_text(s) == "abcdefgh"


def test_arabic_diacritics_tatweel_and_alef_folded():
    assert normalize_text("كَتَبَ") == normalize_text("كتب")
    assert normalize_text("مــدرسة") == "مدرسه"
    assert normalize_text("أإآٱ") == "اااا"
    assert normalize_text("على") == "علي"


def test_presentation_forms_nfkc():
    assert normalize_text("ﻻ") == "لا"


def test_arabic_indic_and_extended_digits_to_ascii():
    assert normalize_text("٠١٢٣٤٥٦٧٨٩") == "0123456789"
    assert normalize_text("۰۱۲۳۴۵۶۷۸۹") == "0123456789"


@pytest.mark.parametrize("s", ["2 400", "2 400", "2 400", "2,400", "2.400", "٢٬٤٠٠"])
def test_thousands_groups_joined_for_words(s):
    assert normalize_text(s) == "2400"


def test_decimal_not_joined_for_words():
    assert normalize_text("1.5") == "1 5"


def test_casefold_and_punctuation_including_arabic_marks():
    assert normalize_text("  Hello, WORLD! ") == "hello world"
    assert normalize_text("نعم، لا؛ ماذا؟") == "نعم لا ماذا"
    assert normalize_text("a+b=c€") == "a b c"
    assert normalize_text("") == ""


@pytest.mark.parametrize(
    "s",
    ["2 400", "2 400", "2 400", "2,400", "٢٬٤٠٠", "2‏400"],
)
def test_numeric_tokens_canonical_forms(s):
    assert numeric_tokens(s) == ["2400"]


def test_numeric_tokens_decimals_and_signs():
    for s in ("120.5", "120,5", "١٢٠٫٥"):
        assert numeric_tokens(s) == ["120.5"]
    assert numeric_tokens("-120") == ["-120"]
    assert numeric_tokens("−120") == ["-120"]
    assert numeric_tokens("+120") == ["120"]
    assert numeric_tokens("20-30") == ["20", "30"]
    assert numeric_tokens("surface_m2: 2400") == ["2400"]
    assert numeric_tokens("m2") == []
    assert numeric_tokens("地块120平方米") == ["120"]
    assert numeric_tokens("بـ120") == ["120"]
    assert numeric_tokens("1.500") == ["1500"]
    assert numeric_tokens("12‏0") == ["120"]
    assert numeric_tokens("007") == ["007"]
    assert numeric_tokens("a 3 et 4") == ["3", "4"]


def test_is_numeric_fact():
    assert is_numeric_fact("120")
    assert is_numeric_fact(" -120 ")
    assert is_numeric_fact("١٢٠")
    assert not is_numeric_fact("120 TND")
    assert not is_numeric_fact("TEST-A-07")
    assert not is_numeric_fact("1 2 3 4")
    assert not is_numeric_fact("")


def test_numeric_tokens_never_return_a_fragment():
    # Letter before a run: nothing. Letter after: the whole number. Malformed run: nothing.
    assert numeric_tokens("1.5x") == ["1.5"]
    assert numeric_tokens("x1.5") == []
    assert numeric_tokens("v2.10.3") == []
    assert numeric_tokens("2.10.3") == []
    assert numeric_tokens("120dt") == ["120"]
    assert numeric_tokens("120m²") == ["120"]
    assert numeric_tokens("12,5%") == ["12.5"]
    # A hyphen between digits is a range separator, not a minus sign: two numbers.
    assert numeric_tokens("3-4") == ["3", "4"]
    assert numeric_tokens("١٢٠٫٥م") == ["120.5"]
