import ast
import time
import unicodedata
from pathlib import Path

from modules.dalila_activities import quotes
from modules.dalila_activities.quotes import collapse_whitespace, quote_on_page

PAGE = "Les activités polluantes sont interdites dans la zone.\nL'entrepôt reste autorisé."


def test_collapse_whitespace_turns_every_run_into_one_space():
    assert collapse_whitespace("a \t\n\r\x0b\x0c  b") == "a b"
    assert collapse_whitespace("a  b c d　e f\x1cg") == "a b c d e f g"


def test_collapse_whitespace_trims_ends_and_changes_nothing_else():
    assert collapse_whitespace("  \n x ") == "x"
    assert collapse_whitespace("    \n") == ""
    assert collapse_whitespace("") == ""
    text = "Été-ÀB'c’d.é;1)"
    assert collapse_whitespace(text) == text


def test_quote_check_ignores_only_whitespace():
    assert quote_on_page("polluantes   sont\tinterdites", PAGE)
    assert quote_on_page("zone.\nL'entrepôt", PAGE)
    assert quote_on_page("zone.  L'entrepôt", PAGE)
    assert quote_on_page("  Les activités polluantes  ", PAGE)
    assert quote_on_page("polluantes sont", "xx polluantes \n sont yy")


def test_quote_is_a_slice_not_a_subsequence():
    assert not quote_on_page("polluantes interdites", PAGE)
    assert not quote_on_page("polluantes sont interdites dans la zone. Extra", PAGE)
    assert not quote_on_page("polluantessont", PAGE)


def test_quote_differing_by_case_is_refused():
    assert not quote_on_page("LES ACTIVITÉS POLLUANTES", PAGE)
    assert not quote_on_page("les activités polluantes", PAGE)


def test_quote_differing_by_an_accent_is_refused():
    assert not quote_on_page("Les activites polluantes", PAGE)
    assert not quote_on_page("L'entrepot reste", PAGE)


def test_quote_composed_versus_decomposed_accent_is_refused():
    # Decision: no Unicode normalisation (no NFC); code points are compared as they are.
    composed = "activités polluantes"
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    assert quote_on_page(composed, "Les " + composed + " ici")
    assert not quote_on_page(decomposed, "Les " + composed + " ici")
    assert not quote_on_page(composed, "Les " + decomposed + " ici")
    assert quote_on_page(decomposed, "Les " + decomposed + " ici")


def test_quote_differing_by_apostrophe_form_is_refused():
    assert not quote_on_page("L’entrepôt reste", PAGE)
    assert not quote_on_page("L'entrepôt reste", "L’entrepôt reste autorisé")
    assert quote_on_page("L'entrepôt reste", PAGE)


def test_empty_quote_is_refused():
    assert not quote_on_page("", PAGE)
    assert not quote_on_page("  \n \t", PAGE)
    assert not quote_on_page("", "")


def test_quote_longer_than_page_or_page_empty_is_refused():
    assert not quote_on_page("something", "")
    assert not quote_on_page("a long quote here", "short")


def test_long_input_is_linear():
    big = ("mot " * 500_000) + "cible exacte" + (" mot" * 500_000)
    start = time.perf_counter()
    assert quote_on_page("cible   exacte", big)
    assert not quote_on_page("cible inexacte", big)
    assert len(collapse_whitespace(" \n" * 2_000_000)) == 0
    assert time.perf_counter() - start < 5


def test_quotes_does_not_import_vocabulary():
    tree = ast.parse(Path(quotes.__file__).read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
            names += [a.name for a in node.names]
    assert not [n for n in names if "vocabulary" in n]
    assert not hasattr(quotes, "normalise")
