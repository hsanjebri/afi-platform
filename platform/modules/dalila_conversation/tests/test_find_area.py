"""parse.find_area: the surface of a sentence whose place words were already replaced by " | " (addendum to #32)."""
import pytest

from modules.dalila_conversation.contract import MAX_REQUESTED_AREA
from modules.dalila_conversation.parse import NON_SURFACE_UNITS, UNCLEAR, find_area, read_area


def test_single_cued_number():
    assert find_area("je cherche 5000 m2 à |", allow_uncued=False) == 5000
    assert find_area("5000m2", allow_uncued=False) == 5000
    assert find_area("نحب ٥٠٠٠ متر مربع في |", allow_uncued=False) == 5000


def test_cued_alone_is_read_without_place():
    assert find_area("5000 m2", allow_uncued=False) == 5000


def test_uncued_needs_a_place():
    assert find_area("Kairwan 2026", allow_uncued=False) is None
    assert find_area("5000", allow_uncued=False) is None
    assert find_area("5000", allow_uncued=True) == 5000


def test_cued_wins_over_uncued():
    assert find_area("2 lots de 5000 m2", allow_uncued=True) == 5000
    assert find_area("2 lots de 5000 m2", allow_uncued=False) == 5000


def test_two_cued_numbers_unclear():
    assert find_area("3000 m2 ou 5000 m2", allow_uncued=False) == UNCLEAR


def test_two_uncued_numbers_unclear():
    assert find_area("| 3000 ou 5000", allow_uncued=True) == UNCLEAR


@pytest.mark.parametrize("text", ["5 hectares à |", "2 ha", "3 km", "5000 mètres", "2 هكتار", "5ha"])
def test_non_surface_unit_is_unclear(text):
    assert find_area(text, allow_uncued=True) == UNCLEAR
    assert find_area(text, allow_uncued=False) == UNCLEAR


def test_square_metre_cues_are_not_units():
    assert find_area("5000 mètres carrés", allow_uncued=False) == 5000
    assert find_area("5000 متر مربع", allow_uncued=False) == 5000
    assert not (NON_SURFACE_UNITS & {"m2", "m²", "م2"})


@pytest.mark.parametrize("text", [
    "-5000 m2", "5,5 m2", "5.5 m2", "0 m2", f"{MAX_REQUESTED_AREA + 1} m2", "50 000 000 m2", "| 5000, |",
])
def test_read_area_checks_apply(text):
    assert find_area(text, allow_uncued=True) == UNCLEAR


def test_read_area_checks_accept_the_maximum():
    assert find_area(f"{MAX_REQUESTED_AREA} m2", allow_uncued=False) == MAX_REQUESTED_AREA


def test_thousand_separator():
    assert find_area("5 000 m2", allow_uncued=False) == 5000


def test_separator_mark_breaks_grouping():
    assert find_area("| 2 500 m2", allow_uncued=False) == 2500
    assert find_area("2 | 500 m2", allow_uncued=False) == 500


def test_number_words():
    assert find_area("deux mille m2", allow_uncued=False) == 2000


@pytest.mark.parametrize("text", ["5000dt", "3eme", "n7eb"])
def test_number_glued_to_letters_skipped(text):
    assert find_area(text, allow_uncued=True) is None


def test_no_number():
    assert find_area("je cherche un terrain", allow_uncued=True) is None
    assert find_area("", allow_uncued=False) is None


def test_read_area_unchanged():
    assert read_area("n7eb 5000 m2 f X") == UNCLEAR
    assert read_area("5000 m2") == 5000
