import unicodedata

import pytest

from modules.agent.contract import MAX_DRAFT_CHARS
from modules.agent.placeholders import FactTable, normalise_draft, validate


@pytest.fixture(params=[("15", "number"), ("ALPHA", "identifier")], ids=["number", "identifier"])
def table(request):
    display, kind = request.param
    t = FactTable()
    t.issue(display, kind=kind, source="tool")
    t.issue("99", kind="number", source="tool")
    return t


def kinds(draft, table, required=()):
    return validate(draft, table, required).kinds


def refused(draft, table, kind, required=()):
    result = validate(draft, table, required)
    assert not result.ok, draft
    assert kind in result.kinds, (draft, result.kinds)


def test_accepts_french_sentence_with_hyphens_and_apostrophes(table):
    draft = "C’est-à-dire qu’il reste ⟦F1⟧ jours, d’après l’outil."
    assert validate(draft, table).ok
    assert validate(unicodedata.normalize("NFD", draft), table).ok
    assert validate("C'est-à-dire qu'il reste ⟦F1⟧ jours.", table).ok


def test_accepts_arabic_sentence(table):
    draft = "كَمْ بَقِيَ مِنَ الأَيَّامِ؟ بَقِيَ ⟦F1⟧ يَوْماً، ثُمَّ ⟦F2⟧ سَاعَةً."
    assert validate(draft, table).ok
    assert validate(unicodedata.normalize("NFD", draft), table).ok


@pytest.mark.parametrize("draft", [
    "(⟦F1⟧).", "« ⟦F1⟧ »", '"⟦F1⟧", puis', "• ⟦F1⟧", "ligne\n• ⟦F1⟧ jours\n  • ⟦F1⟧", "⟦F1⟧", "⟦F1⟧ jours",
    "reste ⟦F1⟧", "reste ⟦F1⟧.", "reste ⟦F1⟧!?", "reste ⟦F1⟧…", "(« ⟦F1⟧ ») ok", "ok ⟦F1⟧\nsuite", "ok ⟦F1⟧ et",
    "“⟦F1⟧”.", "reste ⟦F1⟧؟",
])
def test_accepts_allowed_token_neighbours(draft, table):
    assert validate(draft, table).ok, validate(draft, table).kinds


@pytest.mark.parametrize("draft", ["-(⟦F1⟧)", "- (⟦F1⟧)", "(-⟦F1⟧)", "−(⟦F1⟧)", "(−⟦F1⟧)", "−⟦F1⟧"])
def test_rejects_parenthesised_sign(draft, table):
    refused(draft, table, "char_not_allowed")


@pytest.mark.parametrize("draft", [
    "-⟦F1⟧", "+⟦F1⟧", "±⟦F1⟧", "~⟦F1⟧", "<⟦F1⟧", "=⟦F1⟧", "×⟦F1⟧", "⟦F1⟧ × 2", "a –⟦F1⟧", "a —⟦F1⟧", "a – ⟦F1⟧",
    "‐⟦F1⟧", "a ‐ b ⟦F1⟧", "le délai - voir plus bas - est de ⟦F1⟧ jours", "le délai – plus bas – est ⟦F1⟧",
    "reste ⟦F1⟧ + ⟦F2⟧", "a ÷ b ⟦F1⟧", "a +b ⟦F1⟧", "a-", "-a ⟦F1⟧", "a- b ⟦F1⟧", "a -b ⟦F1⟧", "a/b ⟦F1⟧", "a_b ⟦F1⟧",
])
def test_rejects_signs_and_symbols_anywhere(draft, table):
    refused(draft, table, "char_not_allowed")


@pytest.mark.parametrize("draft", ["⟦F1⟧%", "⟦F1⟧ %", "⟦F1⟧‰", "⟦F1⟧°", "€⟦F1⟧", "⟦F1⟧ $", "⟦F1⟧ /an", "⟦F1⟧ DT €", "a % b"])
def test_rejects_units_and_currency(draft, table):
    refused(draft, table, "char_not_allowed")


@pytest.mark.parametrize("draft", ["⟦F1⟧.ALT", "⟦F1⟧,5", "⟦F1⟧:x", "⟦F1⟧)x", "⟦F1⟧ALT", "⟦F1⟧'s", "⟦F1⟧-bis", "⟦F1⟧’s"])
def test_rejects_glued_after_token(draft, table):
    refused(draft, table, "glued_token")


@pytest.mark.parametrize("draft", ["x(⟦F1⟧", "ALT.⟦F1⟧", "ALT-⟦F1⟧", "ALT⟦F1⟧", "l’⟦F1⟧", "l'⟦F1⟧", "a:⟦F1⟧", "ALT́⟦F1⟧"])
def test_rejects_glued_before_token(draft, table):
    refused(draft, table, "glued_token")


def test_rejects_combining_mark_after_token(table):
    refused("⟦F1⟧́ jours", table, "glued_token")


@pytest.mark.parametrize("draft", ["⟦F1⟧⟦F2⟧", "⟦F1⟧⟦F1⟧", "⟦F1⟧ ⟦F2⟧", "⟦F1⟧, ⟦F2⟧", "⟦F1⟧.⟦F2⟧", "⟦F1⟧ ⟦F1⟧", "⟦F1⟧ (⟦F2⟧)", "⟦F1⟧ • ⟦F2⟧"])
def test_rejects_adjacent_tokens(draft, table):
    refused(draft, table, "adjacent_tokens" if "•" not in draft else "char_not_allowed")


@pytest.mark.parametrize("draft", ["⟦F1⟧ et ⟦F2⟧", "⟦F1⟧\n⟦F2⟧", "⟦F1⟧, puis ⟦F2⟧", "⟦F1⟧ و ⟦F2⟧", "⟦F1⟧\n\n⟦F2⟧", "(⟦F1⟧) ou (⟦F2⟧)"])
def test_accepts_tokens_separated_by_word_or_line_break(draft, table):
    assert validate(draft, table).ok, validate(draft, table).kinds


@pytest.mark.parametrize("digit", ["٣", "۳", "３", "𝟏", "²", "½", "Ⅻ", "7"])
def test_rejects_lookalike_digits(digit, table):
    refused(f"reste {digit} jours", table, "number_outside_token")
    refused(f"reste ⟦F1⟧ jours puis {digit}", table, "number_outside_token")
    refused(f"{digit} ⟦F1⟧", table, "number_outside_token")


@pytest.mark.parametrize("draft", ["⟦F1", "F1⟧", "a ⟦ b ⟦F1⟧", "⟦F01⟧", "⟦Ｆ1⟧", "⟦F１⟧", "⟦f1⟧", "⟦F1 ⟧", "⟦F1⟧⟧", "⟦F0⟧", "⟦F1000⟧"])
def test_rejects_lookalike_tokens(draft, table):
    refused(draft, table, "malformed_token")


@pytest.mark.parametrize("draft", ["〚F1〛", "[F1]", "reste [F1] jours", "⟦F1⟧ [x]"])
def test_rejects_lookalike_brackets(draft, table):
    result = validate(draft, table)
    assert not result.ok
    assert "char_not_allowed" in result.kinds


@pytest.mark.parametrize("bad", ["​", "‍", "‮", "⁦", "﻿", ""])
def test_rejects_invisible_chars(bad, table):
    refused(f"reste ⟦F1⟧{bad} jours", table, "invisible_char")
    refused(f"reste {bad}⟦F1⟧ jours", table, "invisible_char")
    refused(f"bonjour{bad} le délai est de ⟦F1⟧ jours", table, "invisible_char")
    refused(f"{bad}bonjour", table, "invisible_char")


@pytest.mark.parametrize("draft", ["a • b", "⟦F1⟧ • x", "• x • y", "•x", "a\n•", "a\n•x", "x\t• y"])
def test_rejects_bullet_mid_line(draft, table):
    refused(draft, table, "char_not_allowed")


def test_bullet_at_line_start_is_accepted(table):
    assert validate("a\n  • b\n• ⟦F1⟧ jours", table).ok


@pytest.mark.parametrize("draft", ["a\tb ⟦F1⟧", "a\rb ⟦F1⟧", "reste ⟦F1⟧ \r", "\t⟦F1⟧", "a\x0bb", "a\x0cb", "a b"])
def test_rejects_tab_and_lone_carriage_return(draft, table):
    refused(draft, table, "char_not_allowed") if " " not in draft else None
    assert not validate(draft, table).ok


def test_crlf_is_normalised(table):
    assert normalise_draft("a\r\nb\r\n") == "a\nb\n"
    assert normalise_draft("a\rb") == "a\rb"
    assert validate("une ligne\r\nreste ⟦F1⟧ jours\r\n• ok", table).ok
    assert normalise_draft(unicodedata.normalize("NFD", "é")) == "é"


def test_rejects_unknown_and_missing_required(table):
    refused("reste ⟦F9⟧ jours", table, "unknown_token")
    refused("reste ⟦F3⟧ jours", table, "unknown_token")
    refused("reste ⟦F1⟧ jours", table, "missing_required", required=["⟦F2⟧"])
    problems = validate("reste ⟦F1⟧ jours", table, ["⟦F1⟧", "⟦F2⟧"]).problems
    assert [(p.kind, p.token) for p in problems] == [("missing_required", "⟦F2⟧")]
    assert validate("reste ⟦F1⟧ et ⟦F2⟧ jours", table, ["⟦F1⟧", "⟦F2⟧"]).ok
    assert validate("reste jours", table, []).ok


def test_length_boundary(table):
    assert validate("a" * MAX_DRAFT_CHARS, table).ok
    result = validate("a" * (MAX_DRAFT_CHARS + 1), table)
    assert not result.ok and result.kinds == ["too_long"]
    assert validate("a" * (MAX_DRAFT_CHARS - 5) + " ⟦F1⟧", table).ok


@pytest.mark.parametrize("draft", ["", " ", "\n", " ", " \n  ", "• ", ".", "« »", "•\n• "])
def test_blank_refused(draft, table):
    result = validate(draft, table)
    assert not result.ok and result.kinds == ["blank"]


def test_token_alone_is_not_blank(table):
    assert validate("⟦F1⟧", table).ok


def test_kinds_are_deduplicated_in_order(table):
    result = validate("a​ 7 ⟦F1⟧% 8", table)
    assert result.kinds == ["invisible_char", "number_outside_token", "char_not_allowed", "glued_token"]
