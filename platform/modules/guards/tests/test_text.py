import pytest

from modules.guards.text import (
    CONFUSABLES,
    digit_runs,
    exact_key,
    name_key,
    normalise,
    skeleton,
    to_original,
)
from modules.guards.tests.timing import bounded

INVISIBLE = (
    ["​", "‌", "‍", "‎", "‏", "­", "﻿"]
    + [chr(c) for c in range(0x202A, 0x202F)]
    + [chr(c) for c in range(0x2066, 0x206A)]
)


def runs(text):
    return digit_runs(normalise(text))


def test_every_digit_script_becomes_ascii():
    scripts = [0x30, 0x660, 0x6F0, 0xFF10, 0x966, 0x9E6, 0xE50, 0x1D7CE, 0x1D7D8]
    for base in scripts:
        written = "".join(chr(base + d) for d in range(10))
        assert normalise(written).text == "0123456789"


def test_invisible_characters_are_dropped():
    for ch in INVISIBLE:
        n = normalise(f"a{ch}b")
        assert n.text == "ab"
        assert n.origin == (0, 2)


def test_dashes_and_spaces_are_unified():
    assert normalise("a‐b‑c‒d–e—f―g−h﹣i－j").text == "a-b-c-d-e-f-g-h-i-j"
    assert normalise("a b\tc d e　f\ng").text == "a b c d e f g"


def test_tashkeel_tatweel_and_letter_folding():
    assert normalise("مُحَمَّد").text == "محمد"
    assert normalise("كـــتاب").text == "كتاب"
    assert normalise("أ إ آ ٱ").text == "ا ا ا ا"
    assert normalise("ة ى ی ؤ ئ ک ہ").text == "ه ي ي و ي ك ه"
    assert normalise("café Ünï").text == "cafe uni"


def test_confusables_fold_to_latin():
    for key, latin in CONFUSABLES.items():
        assert normalise(key, casefold=False).text == latin
        assert normalise(key, casefold=False, confusables=False).text == key
        if key == key.lower():
            assert normalise(key).text == latin
    assert normalise("Фake").text != "fake"  # not in the table
    assert normalise("Аlpha Ѕtudio").text == "alpha studio"
    assert normalise("ΑΒΕ").text == "abe"
    assert len(CONFUSABLES) >= 2 * 34


def test_fullwidth_and_math_letters():
    assert normalise("ＦＡＫＥ＠ｅｘａｍｐｌｅ").text == "fake@example"
    assert normalise("𝐅𝐚𝐤𝐞 𝓝𝓪𝓶𝓮").text == "fake name"
    assert normalise("ﬁn").text == "fin"
    assert normalise("Ab", casefold=False).text == "Ab"


def test_spans_map_back_to_original():
    original = "x​ﬁ­ ١٢ Ab"
    n = normalise(original)
    assert n.text == "xfi 12 ab"
    assert len(n.origin) == len(n.text)
    # expansion: both letters of the ligature come from the same original character
    assert n.origin[1] == n.origin[2] == original.index("ﬁ")
    s = n.text.index("fi")
    assert to_original(n, s, s + 2) == (original.index("ﬁ"), original.index("ﬁ") + 1)
    s = n.text.index("12")
    a, b = to_original(n, s, s + 2)
    assert original[a:b] == "١٢"
    # deletion: a span across dropped characters includes them
    a, b = to_original(n, 0, 3)
    assert original[a:b] == "x​ﬁ"
    assert to_original(n, 3, 3) == (n.origin[3], n.origin[3])
    assert to_original(n, len(n.text), len(n.text)) == (len(original), len(original))
    assert to_original(normalise(""), 0, 0) == (0, 0)
    with pytest.raises(ValueError):
        to_original(n, 0, len(n.text) + 1)


def test_digit_runs_join_separators():
    for written in ["0 0 0 0 0 0 0 0", "0000-0000", "00.00.00.00", "0000/0000", "00_00 (00) 00", "٠٠٠٠-٠٠٠٠"]:
        found = runs(written)
        assert len(found) == 1, written
        assert found[0].digits == "0" * 8
        assert (found[0].start, found[0].end) == (0, len(written)), written
    z = "0​0‌0‍0‎0‪0⁦­0﻿0"
    found = runs(z)
    assert len(found) == 1 and found[0].digits == "0" * 8
    assert (found[0].start, found[0].end) == (0, len(z))
    mixed = runs("00٠٠۰۰００")
    assert len(mixed) == 1 and mixed[0].digits == "0" * 8
    three = runs("00   00")
    assert len(three) == 1
    assert len(runs("00    00")) == 2  # four spaces end a number
    assert len(runs("00 - - 00")) == 2
    assert len(runs("00 a 00")) == 2
    # span excludes surrounding text
    r = runs("ref: 0000-0000.")[0]
    assert (r.start, r.end) == (5, 14)
    assert r.written == "0000-0000"


def test_commas_do_not_join():
    assert [r.digits for r in runs("1000,5")] == ["1000", "5"]
    assert [r.digits for r in runs("articles 12, 13, 14, 15")] == ["12", "13", "14", "15"]


def test_digit_run_groups_and_plus():
    r = runs("+216 99 000 000")[0]
    assert r.digits == "21699000000"
    assert r.groups == (3, 2, 3, 3)
    assert r.plus_before is True
    r = runs("tel +(216) 00000000")[0]
    assert r.plus_before is True and r.groups == (3, 8)
    assert runs("0000-0000")[0].plus_before is False
    assert runs("+ab 0000")[0].plus_before is False
    assert runs("+abcd 0000")[0].plus_before is False
    assert runs("1+2")[1].plus_before is True
    assert runs("12345678")[0].groups == (8,)


def test_skeleton_boundaries():
    s = skeleton("Fake-Name .Alpha")
    assert s.text == "fakenamealpha"
    assert len(s.origin) == len(s.boundary) == len(s.text)
    assert s.boundary[0] is False
    assert [i for i, b in enumerate(s.boundary) if b] == [4, 8]
    assert s.origin[4] == 5
    original = "Fake-Name .Alpha"
    assert original[s.origin[8]] == "A"
    # 0 and 1 are folded to o and l; invisible characters are not boundaries
    s = skeleton("l0​1")
    assert s.text == "lol" and not any(s.boundary)
    assert skeleton("...").text == ""


def test_name_key_is_variant_insensitive():
    base = name_key("Societe Fictive Omega")
    for variant in [
        "SOCIETE  FICTIVE  OMEGA",
        "Société Fictive Oméga",
        "Soc.iete-Fictive_Omega",
        "Sоcietе Fictivе Omеga",  # Cyrillic homoglyphs
        "ＳＯＣＩＥＴＥ ＦＩＣＴＩＶＥ ＯＭＥＧＡ",
        "Societe​ Fictive Omega",
    ]:
        assert name_key(variant) == base, variant
    assert name_key("مُحَمَّد أحمد") == name_key("محمد احمد")
    assert name_key("Societe Fictive Delta") != base


def test_exact_key_keeps_separators():
    assert exact_key("0.007 DT") != exact_key("0007 DT")
    assert exact_key("1000,5 DT") != exact_key("10005 DT")
    assert exact_key("1 000 DT") != exact_key("1000 DT")
    assert exact_key("١٠٠٠  DT") == exact_key("1000 DT") == "1000 DT"
    assert exact_key("١٠٠٠ \t DT ") == "1000 DT"
    assert exact_key("Abc DT") != exact_key("abc DT")
    assert exact_key("1​000") == "1​000"
    assert exact_key("1٫5") == "1٫5"
    assert exact_key("  ") == ""


def test_everything_is_linear_on_adversarial_input():
    size = 200_000
    texts = ["0 " * (size // 2), "0" * size, "a-" * (size // 2), "​" * size, "+0 " * (size // 3),
             "ﬁ" * (size // 4)]
    for t in texts:
        with bounded(t[:4], hard_limit_s=10):  # a multiple of the reference workload, then a loose hard limit
            n = normalise(t)
            digit_runs(n)
            skeleton(t)
            exact_key(t)


@pytest.mark.parametrize("filler", ["\u3164", "\u2800", "\uffa0", "\u115f", "\u1160", "\u17b4", "\u17b5"])
def test_invisible_fillers_are_dropped(filler):
    assert normalise(f"0000{filler}0000").text == "00000000"
    assert exact_key("1") == "1"
    runs = digit_runs(normalise(f"0000{filler}0000"))
    assert [r.digits for r in runs] == ["00000000"]
    assert skeleton(f"ab{filler}cd").text == "abcd"


def test_whitespace_run_between_digit_groups_is_bounded():
    # up to three spaces or tabs on each side of a line break, and up to one blank line, are one separator
    for gap in ("   ", "\t\t\t", "\n", "\r\n", "   \n", " \u00a0\u202f\n", "\n\n", "\r\n\r\n", "  \n\n  ", "   \n   "):
        runs = digit_runs(normalise(f"0000{gap}0000"))
        assert [r.digits for r in runs] == ["00000000"], repr(gap)
        assert runs[0].groups == (4, 4)
    for gap in ("    ", "\t\t\t\t\t", "\n\n\n", " " * 500, " \u00a0\u202f \n ", "\n    ", " " * 17):
        runs = digit_runs(normalise(f"0000{gap}0000"))
        assert [r.digits for r in runs] == ["0000", "0000"], repr(gap)


def test_gap_between_digit_groups_is_bounded_in_original_characters():
    filler = "\u200b"
    for dashes, joined in ((15, True), (16, False)):  # a one character separator and invisible ones: 16 versus 17
        runs = digit_runs(normalise("0000-" + filler * dashes + "0000"))
        assert len(runs) == (1 if joined else 2), dashes
    assert [r.digits for r in digit_runs(normalise("Tel 25" + " " * 1100 + "555 777"))] == ["25", "555777"]


def test_whitespace_run_counts_once_but_other_joiners_still_count():
    assert [r.digits for r in digit_runs(normalise("00 -  00"))] == ["0000"]
    assert [r.digits for r in digit_runs(normalise("00 - - -00"))] == ["00", "00"]


def test_normalise_max_chars_stops_early():
    from modules.guards.text import TextTooLong

    assert normalise("ab", max_chars=2).text == "ab"
    with pytest.raises(TextTooLong):
        normalise("abc", max_chars=2)
    with pytest.raises(TextTooLong):
        normalise("\ufdfa", max_chars=5)
