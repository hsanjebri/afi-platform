import pytest

from modules.language.tokens import fact_tokens


def facts(text):
    return [f"{t.kind}:{t.canonical}" for t in fact_tokens(text, frozenset())]


def same(a, b):
    assert facts(a) == facts(b), (a, b)


def differ(a, b):
    assert facts(a) != facts(b), (a, b)
    assert facts(b) != facts(a)


def test_grouping_vs_decimal_arabic():
    assert facts("١٬٥٠٠") == ["num:1500"]
    assert facts("١٫٥٠٠") == ["num:1.500"]
    differ("١٬٥٠٠", "١٫٥٠٠")
    same("١٬٥٠٠", "1500")


def test_digits_swapped_across_decimal():
    differ("١٢٫٥٠", "٥٠٫١٢")
    assert facts("١٢٫٥٠") == ["num:12.50"]


def test_sign_matters():
    differ("-10", "10")
    same("−10", "-10")
    differ("+216", "216")
    assert facts("+216") == ["num:+216"]


def test_sign_after_non_run_character():
    differ("balance=-10 TND", "balance=10 TND")
    assert facts("balance=-10 TND") == ["num:-10 TND"]
    assert facts("balance=10 TND") == ["num:10 TND"]
    for text in ("(-10)", "x=-10", "a:-5", "/-3", '"-7"', "«-7»", "x -4"):
        assert facts(text)[0].startswith("num:-"), text
    same("=−10", "=-10")
    assert facts("=-١٠") == ["num:-10"]
    assert facts("(−١٠)") == ["num:-10"]


def test_hyphen_after_run_character_is_not_sign():
    assert facts("TEST-A-07") == ["id:TEST-A-07"]
    assert facts("3-4") == ["cmp:3-4"]
    assert facts("2026-11-27") == ["cmp:2026-11-27"]
    assert facts("ب-10") == ["id:ب-10"]
    assert facts("5+3") == ["num:5", "num:3"]
    for text in ("TEST-A-07", "3-4", "2026-11-27", "ب-10"):
        assert not any("-" == f.split(":", 1)[1][0] for f in facts(text))


def test_currency_matters():
    differ("100 TND", "100 EUR")
    same("100 TND", "100 DT")
    same("100 TND", "100TND")
    same("100 TND", "100 دينار")
    same("100 TND", "100 tnd")
    same("€100", "100 EUR")
    same("100 €", "100 EUR")
    assert facts("100 TND") == ["num:100 TND"]
    differ("100 TND", "100")


def test_unit_must_end_at_boundary():
    assert facts("100 dinarsx") == ["num:100"]
    assert facts("100  TND") == ["num:100"]  # two spaces: not attached


def test_percent_and_surface_units():
    same("15%", "15 %")
    same("15%", "15 ٪")
    assert facts("15%") == ["num:15 PCT"]
    same("120 m2", "120 m²")
    same("120 m2", "120 م²")
    same("120 m2", "120m2")
    differ("120 m2", "120 m3")
    assert facts("120 m2") == ["num:120 M2"]


def test_ambiguous_single_separator_kept_exact():
    assert facts("1,500") == ["amb:1,500"]
    assert facts("1.500") == ["amb:1.500"]
    differ("1,500", "1.500")
    differ("1,500", "1500")
    differ("1.500", "1500")


def test_decimal_comma_equals_decimal_point():
    same("1,5", "1.5")
    same("1,5", "١٫٥")
    assert facts("1,5") == ["num:1.5"]


def test_both_separators():
    same("1,500.75", "1.500,75")
    same("1,500.75", "1500.75")
    assert facts("1,500.75") == ["num:1500.75"]


@pytest.mark.parametrize("sep", [" ", " ", " ", " "])
def test_space_grouping(sep):
    same(f"1{sep}250{sep}000", "1250000")
    same(f"1{sep}500,75", "1500.75")
    assert facts(f"1{sep}250{sep}000 TND") == ["num:1250000 TND"]


def test_space_grouping_limits():
    assert facts("12 3456") == ["num:12", "num:3456"]
    assert facts("1 250 TND 300") == ["num:1250 TND", "num:300"]
    assert facts("1  250") == ["num:1", "num:250"]
    assert facts("-1 250") == ["num:-1", "num:250"]


def test_trailing_zeros_and_leading_zeros_kept():
    differ("12.50", "12.5")
    differ("07", "7")
    assert facts("12.50") == ["num:12.50"]
    assert facts("07") == ["num:07"]


def test_dash_inside_run_is_not_sign():
    assert facts("TEST-A-07") == ["id:TEST-A-07"]
    assert facts("2026-03-12") == ["cmp:2026-03-12"]


def test_malformed_grouping_is_cmp():
    assert facts("1,50,0") == ["cmp:1,50,0"]
    assert facts("1.2.3") == ["cmp:1.2.3"]
    assert facts("1,234,56") == ["cmp:1,234,56"]
    assert facts("1٬٥٠٠٫5") == ["num:1500.5"]
