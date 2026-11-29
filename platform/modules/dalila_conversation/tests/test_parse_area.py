"""`read_area`: one whole number, spaces as thousand separators, one optional cue, nothing else."""
import pytest

from modules.dalila_conversation.contract import MAX_REQUESTED_AREA
from modules.dalila_conversation.parse import UNCLEAR, read_area


def test_plain():
    assert read_area("5000") == 5000


@pytest.mark.parametrize("cue", ["m2", "m²", "متر مربع", "mètres carrés", "M2", "م2"])
def test_with_cue(cue):
    assert read_area(f"5000 {cue}") == 5000
    assert read_area(f"5000{cue}") == 5000


@pytest.mark.parametrize("space", [" ", "\u00a0", "\u202f", "\u2009"])
def test_thousand_space(space):
    assert read_area(f"5{space}000") == 5000
    assert read_area(f"7{space}500{space}000") == 7_500_000


def test_arabic_indic_digits():
    assert read_area("٥٠٠٠") == 5000
    assert read_area("٥٠٠٠ متر مربع") == 5000


def test_extended_arabic_indic_digits():
    assert read_area("۵۰۰۰") == 5000


def test_two_numbers_unclear():
    assert read_area("5000 ou 6000") == UNCLEAR
    assert read_area("entre 5000 et 6000") == UNCLEAR


@pytest.mark.parametrize("text", ["5,5", "5.5", "5,5 ha", "0.5", "٥٫٥"])
def test_decimal_unclear(text):
    assert read_area(text) == UNCLEAR


@pytest.mark.parametrize("text", ["5 ha", "5 hectares", "5 هكتار", "5ha"])
def test_hectare_unclear(text):
    assert read_area(text) == UNCLEAR


def test_zero_unclear():
    assert read_area("0") == UNCLEAR


@pytest.mark.parametrize("text", [str(MAX_REQUESTED_AREA), str(MAX_REQUESTED_AREA) + " m2"])
def test_upper_bound_accepted(text):
    assert read_area(text) == MAX_REQUESTED_AREA


def test_bound_above_unclear():
    assert read_area(str(MAX_REQUESTED_AREA + 1)) == UNCLEAR


def test_one_is_accepted():
    assert read_area("1") == 1


def test_superscript_is_not_a_digit():
    assert read_area("²") is None
    assert read_area("5000²") == UNCLEAR


def test_no_number_is_none():
    for text in ["", "   ", "bonjour", "n7eb terrain"]:
        assert read_area(text) is None


def test_a_word_before_the_number_is_ignored():
    assert read_area("il me faut 5000 m2") == 5000
    assert read_area("نحب 5000 م2") == 5000


def test_an_unknown_word_after_the_number_is_unclear():
    assert read_area("5000 pouces") == UNCLEAR


def test_a_badly_grouped_number_is_unclear():
    assert read_area("5 0000") == UNCLEAR


@pytest.mark.parametrize("text", ["-5000", "+5000", "\u22125000", "-1"])
def test_signed_number_unclear(text):
    # a sign glued to the number: no surface is signed, so the visitor probably meant something else
    assert read_area(text) == UNCLEAR


def test_detached_sign_is_ignored_like_a_word():
    # the space breaks the glue: this is already "a word before the number", left as it was before the sign rule
    assert read_area("- 5000") == 5000


def test_hyphen_after_number_unclear():
    # the tail is not a cue, so this was already unclear; pinned so a later relaxation cannot accept "5000-"
    assert read_area("5000-") == UNCLEAR


# ---- number words (#220) ----

@pytest.mark.parametrize("text,area", [
    ("deux mille mètres carrés", 2000),
    ("deux mille cinq cents", 2500),
    ("نحب ألفين متر مربع", 2000),
    ("ثلاث آلاف و خمسمية متر مربع", 3500),
    ("زوز آلاف م2", 2000),
    ("dix millions", 10_000_000),             # MAX_REQUESTED_AREA, the upper bound
])
def test_number_words_are_read(text, area):
    assert read_area(text) == area


@pytest.mark.parametrize("text", ["cinq mille ou six mille", "onze millions", "zéro", "deux mille hectares"])
def test_number_words_keep_the_rules(text):
    assert read_area(text) == UNCLEAR


def test_no_number_word_is_still_no_number():
    assert read_area("un terrain s'il vous plaît") is None
