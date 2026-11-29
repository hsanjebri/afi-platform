"""Term rules: character set, normalization, bounds, full guards scan."""
import pytest

from modules.dalila_learning import terms
from modules.dalila_learning.terms import (
    bounds_problem, capture_term, charset_problem, guards_problem, normalize_term,
)


def test_quoted_email_never_captured():
    assert capture_term('"alice"@example.test') is None


def test_amount_never_captured():
    assert capture_term("5dt") is None
    assert guards_problem("5dt") == "guards_finding"


def test_email_and_titled_name_refused_before_normalization():
    assert capture_term("alice@example.test") is None
    assert capture_term("Mme Alice Martin") is None
    assert charset_problem("alice@example.test") == "charset"


@pytest.mark.parametrize("raw", ["a@b", 'a"b', "a.b", "a,b", "a/b", "a$", "a€", "ab1", "ab0", "ab4", "ab6",
                                 "ab😀", "ab\tcd", "ab\n", "9", "ab 9", "a9"])
def test_charset_refused(raw):
    assert charset_problem(raw) == "charset"


@pytest.mark.parametrize("raw", ["l'ariana", "l’ariana", "ben-arous", "sfa9s", "  tunis  ", "تونس", "صَفَاقِــس", "été"])
def test_charset_accepted(raw):
    assert charset_problem(raw) is None


def test_arabizi_digit_needs_two_letters_in_word():
    assert charset_problem("9") == "charset"
    assert charset_problem("a9") == "charset"
    assert charset_problem("a9b") is None
    assert charset_problem("sfa9s 9") == "charset"


def test_normalization():
    assert normalize_term("  ARIANA ") == "ariana"
    assert normalize_term("Médenine") == "medenine"
    assert normalize_term("صَفَاقِــس") == normalize_term("صفاقس")
    assert normalize_term("l'ariana") == "l ariana"
    assert normalize_term("l’ariana") == "l ariana"
    assert normalize_term("ben-arous") == "ben arous"


def test_length_bounds():
    assert bounds_problem("a") == "too_short"
    assert bounds_problem("ab") is None
    assert bounds_problem("a" * 40) is None
    assert bounds_problem("a" * 41) == "too_long"


def test_word_bounds():
    assert bounds_problem("ab cd ef gh") is None
    assert bounds_problem("ab cd ef gh ij") == "too_many_words"


def test_digit_bounds():
    assert bounds_problem("a2b3c5") is None
    assert bounds_problem("a2b3c5d7") == "digits"
    assert bounds_problem("ab23") == "digits"


def test_script_bounds():
    assert bounds_problem("تونس 3") == "digits"
    assert bounds_problem("تونس ab") == "mixed_script"
    assert bounds_problem("22") == "no_script"


def test_capture_accepts_clean_terms():
    assert capture_term("Sfa9s") == "sfa9s"
    assert capture_term("Ben-Arous") == "ben arous"
    assert capture_term("صَفَاقِس") == normalize_term("صفاقس")


def test_capture_applies_bounds_end_to_end():
    assert capture_term("a") is None
    assert capture_term("ab") == "ab"
    assert capture_term("a" * 41) is None
    assert capture_term("ab cd ef gh ij") is None


def test_capture_never_raises():
    assert capture_term("a" * 2_000_000) is None
    assert capture_term(None) is None  # type: ignore[arg-type]


def test_guards_exception_gives_none(monkeypatch):
    import modules.guards.contract as guards

    def boom(request):
        raise RuntimeError("down")

    monkeypatch.setattr(guards, "scan_outbound", boom)
    assert guards_problem("ariana") == "guards_refused"
    assert capture_term("ariana") is None


def test_clean_term_passes_guards():
    assert guards_problem("ariana") is None
    assert terms.SCAN_TASK == "dalila_learning.term_scan"
