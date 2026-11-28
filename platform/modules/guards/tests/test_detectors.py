import random
import re
import unicodedata

import pytest

from modules.guards.detectors import (
    FINDING_ORDER,
    PATTERN_KINDS,
    PSEUDONYM_ORDER,
    Detection,
    TooComplex,
    _ARABIC_HONORIFICS,
    _LATIN_HONORIFICS,
    detect,
    resolve,
)
from modules.guards import scanner
from modules.guards.tests.timing import bounded


# processor time of the calling thread, compared with a reference workload (see timing.py); the hard 5 s
# limit stays an assertion too


def found(text, **kw):
    return [(d.kind, text[d.start : d.end]) for d in detect(text, **kw)]


def merged(text, **kw):
    """Findings after overlapping spans are merged, as redaction sees them."""
    return [(d.kind, text[d.start : d.end]) for d in resolve(detect(text, **kw), FINDING_ORDER)]


def kinds(text, **kw):
    return [d.kind for d in detect(text, **kw)]


def known_bidder(*names):
    return {"bidder_name": list(names)}


# digits


def test_cin_plain_8_digits():
    assert kinds("0000000") == []
    assert found("11111111") == [("cin", "11111111")]
    assert found("a 111111111 b") == [("cin", "111111111")]
    assert found("a 111111111111111111111111 b") == [("cin", "111111111111111111111111")]


def test_cin_spaced_digits():
    assert found("0 0 0 0 0 0 0 0") == [("cin", "0 0 0 0 0 0 0 0")]
    assert found("CIN 0  0 0 0  0 0 0 0") == [("cin", "0  0 0 0  0 0 0 0")]


def test_cin_hyphen_arabic_indic():
    assert found("CIN ٠٠٠٠-٠٠٠٠") == [("cin", "٠٠٠٠-٠٠٠٠")]


def test_cin_dots_and_slashes():
    assert found("00.00.00.00") == [("cin", "00.00.00.00")]
    assert found("00/00/00/00") == [("cin", "00/00/00/00")]
    assert found("0000.0000") == [("cin", "0000.0000")]
    assert found("0000_0000") == [("cin", "0000_0000")]


def test_cin_zero_width_between_digits():
    text = "id 0000​0000 ok"
    assert found(text) == [("cin", "0000​0000")]
    text = "id 0‌0‍0​0﻿0­0000 ok"
    assert kinds(text) == ["cin"]


def test_cin_bidi_controls_between_digits():
    text = "id 0000‪‬0000 ok"
    assert found(text) == [("cin", "0000‪‬0000")]
    assert kinds("id 0000‏0000⁦ ok") == ["cin"]


def test_cin_mixed_digit_scripts():
    assert found("٠٠٠٠0000") == [("cin", "٠٠٠٠0000")]
    assert found("۰۰۰۰ ００００") == [("cin", "۰۰۰۰ ００００")]
    assert found("٠0۰0٠0۰0") == [("cin", "٠0۰0٠0۰0")]


def test_phone_variants():
    for text in [
        "+216 99 000 000",
        "0021699000000",
        "99.000.000",
        "99 000 000",
        "(+216) 99-000-000",
        "+٢١٦ ٩٩ ٠٠٠ ٠٠٠",
        "٩٩.٠٠٠.٠٠٠",
        "00216 99 000 000",
    ]:
        assert found(text) == [("phone", text.lstrip("("))], text


def test_phone_is_not_a_plain_8_digits_starting_1():
    assert kinds("11 000 000") == ["cin"]


def test_rne_variants():
    assert found("0000000Z") == [("rne", "0000000Z")]
    assert found("0000000 Z/A/M/000") == [("rne", "0000000 Z/A/M/000")]
    assert found("000 0000-Z") == [("rne", "000 0000-Z")]
    assert found("RNE ٠٠٠٠٠٠٠ Z") == [("rne", "٠٠٠٠٠٠٠ Z")]
    assert kinds("000000Z") == []
    assert kinds("0000000 and more") == []


def test_comma_list_is_not_an_identifier():
    assert kinds("articles 12, 13, 14, 15") == []
    assert kinds("1,2,3,4,5,6,7,8,9") == []
    assert kinds("0,0,0,0,0,0,0,0") == []


# exemptions


def test_valid_dates_are_not_identifiers():
    for text in ["2026-11-27", "27/11/2026", "27.11.2026", "2026/11/27", "27-11-2026"]:
        assert kinds(text) == [], text
    assert kinds("le 2026-11-27 a Tunis") == []
    assert found("le 2026-11-27, CIN 00000000") == [("cin", "00000000")]


def test_invalid_date_shape_is_an_identifier():
    assert found("2026-13-45") == [("cin", "2026-13-45")]
    assert found("2026-11/27") == [("cin", "2026-11/27")]
    assert found("2026.11.27") == [("cin", "2026.11.27")]
    assert found("2026-11-27 00000000") == [("cin", "2026-11-27 00000000")]
    assert found("1800-01-01") == [("cin", "1800-01-01")]


def test_date_range_is_not_an_identifier():
    for text in [
        "27/11/2026 - 30/11/2026",
        "2026-11-27 2026-11-30",
        "2026-11-27 2026-11-28 2026-11-29 2026-11-30",
        "27.11.2026 / 30.11.2026",
        "du 27/11/2026 - 30/11/2026 inclus",
    ]:
        assert kinds(text) == [], text


def test_date_followed_by_identifier_is_still_caught():
    assert found("2026-11-27 00000000") == [("cin", "2026-11-27 00000000")]
    assert found("27/11/2026 - 00000000") == [("cin", "27/11/2026 - 00000000")]
    assert found("27/11/2026 - 30/13/2026") == [("cin", "27/11/2026 - 30/13/2026")]
    assert found("2026-11-27 2026-11-30 12345678") == [("cin", "2026-11-27 2026-11-30 12345678")]
    assert found("2026-11-27 2026-11-3") == [("cin", "2026-11-27 2026-11-3")]


def test_text_number_after_legal_keyword_is_not_an_identifier():
    assert kinds("décret n° 2014-1039") == []
    assert kinds("الأمر عدد 2014-1039") == []
    assert kinds("Loi 2014-1039") == []
    assert kinds("circulaire 2014-1039") == []


def test_same_shape_without_keyword_is_an_identifier():
    assert found("CIN 2014-1039") == [("cin", "2014-1039")]
    assert found("décret " + "x" * 30 + " 2014-1039") == [("cin", "2014-1039")]
    assert found("décret 00000000") == [("cin", "00000000")]
    assert found("décret 1799-1039") == [("cin", "1799-1039")]
    assert found("décret n° 2014-1039, CIN 00000000") == [("cin", "00000000")]


# email


def test_email_plain():
    text = "Write to fake.person@example.invalid now."
    assert found(text) == [("email", "fake.person@example.invalid")]
    assert found("mail person@example.invalid.") == [("email", "person@example.invalid")]


def test_email_cyrillic_letter():
    text = "fake.реrson@example.invalid"
    assert found(text) == [("email", text)]


def test_email_fullwidth_at():
    text = "fake.person＠example.invalid"
    assert found(text) == [("email", text)]


def test_email_bracket_at():
    for text in ["fake.person[at]example.invalid", "fake.person(at)example.invalid", "fake.person{at}example.invalid"]:
        assert found(text) == [("email", text)], text


def test_not_an_email():
    assert kinds("a@b") == []
    assert kinds("@example.invalid") == []
    assert kinds("a @ example.invalid") == []
    assert kinds("person@") == []


# amounts


def test_amounts():
    assert found("1 000 DT") == [("amount", "1 000 DT")]
    assert kinds("1000") == []
    assert found("1 000,500 dinars") == [("amount", "1 000,500 dinars")]
    assert found("٣٠٠٠ دينار") == [("amount", "٣٠٠٠ دينار")]
    assert found("TND 2 500") == [("amount", "TND 2 500")]
    assert found("5 millimes") == [("amount", "5 millimes")]
    assert found("3 مليون") == [("amount", "3 مليون")]
    assert found("1000DT") == [("amount", "1000DT")]
    assert kinds("1000 adt") == []
    assert kinds("DT") == []


def test_amount_run_is_not_a_cin():
    assert found("12 345 678 DT") == [("amount", "12 345 678 DT")]
    assert found("TND 12 345 678") == [("amount", "TND 12 345 678")]


def test_amount_not_reported_when_kind_not_requested():
    assert kinds("12 345 678 DT", pattern_kinds=frozenset({"cin"})) == []


# names


def test_honorific_names():
    assert found("M. Fakename Alpha est venu") == [("person_name", "Fakename Alpha")]
    assert found("Mme Fakename") == [("person_name", "Fakename")]
    assert found("Dr. Aaa Bbb Ccc Ddd") == [("person_name", "Aaa Bbb Ccc")]
    assert found("Monsieur Jean-Fake Alpha") == [("person_name", "Jean-Fake Alpha")]
    text = "السَّيِّد فلان الفلاني"
    assert found(text) == [("person_name", "فلان الفلاني")]
    assert found("الدكتورة فلانة") == [("person_name", "فلانة")]
    assert kinds("Fakename Alpha est venu") == []
    assert kinds("Mr fakename") == []
    assert kinds("me Fakename") == []
    assert kinds("M Fakename") == []


def test_arabic_honorific_with_proclitic():
    for honorific in ["والسيد", "للسيد", "بالسيدة", "فالسيد", "وبالسيد", "والسَّيِّد"]:
        text = honorific + " فلان الفلاني"
        assert found(text) == [("person_name", "فلان الفلاني")], honorific
    assert kinds("والدكتور فلان") == ["person_name"]
    assert kinds("وسيد فلان") == []
    assert kinds("بالسيدة") == []


def test_known_name_homoglyphs():
    name = "Zorglub Testeur"
    variants = [
        "Zorglub Testeur",
        "Zоrglub Testeur",
        "Zοrglub Testeur",
        "Ｚｏｒｇｌｕｂ Ｔｅｓｔｅｕｒ",
        "Z0rglub Testeur",
        "Z.o.r.g.l.u.b Testeur",
        "ZORGLUB  testeur",
        "Zörglüb Téstëur",
        "Z​orglub Testeur",
    ]
    for variant in variants:
        text = "Offre de " + variant + " recue"
        assert found(text, known=known_bidder(name)) == [("bidder_name", variant)], variant


def test_known_name_not_inside_a_word():
    assert kinds("Omegax", known=known_bidder("Omega")) == []
    assert kinds("xOmega", known=known_bidder("Omega")) == []
    assert found("Societe Omega.", known=known_bidder("Omega")) == [("bidder_name", "Omega")]
    assert found("Omega", known=known_bidder("Omega")) == [("bidder_name", "Omega")]


def test_arabic_known_name_variants():
    known = {"person_name": ["يوسف الكيلاني"]}
    for text in ["يوسف الكيلاني", "يُوسُف الكيلاني", "یوسف الکیلانی", "ويوسف الكيلاني"]:
        hits = detect(text, known=known)
        assert [d.kind for d in hits] == ["person_name"], text
        assert hits[0].end == len(text)
    hit = detect("ويوسف الكيلاني", known=known)[0]
    assert hit.start == 1
    assert detect("وابويوسف الكيلاني", known=known) == []


def test_known_value_under_two_chars_ignored():
    assert detect("a b a", known=known_bidder("a")) == []
    assert detect("a . b", known=known_bidder(".", " ", "")) == []
    assert kinds("ab", known=known_bidder("ab")) == ["bidder_name"]


def test_known_keys_become_kinds():
    known = {"confidential_document_id": ["AO-0000-X"], "person": ["Fakename Alpha"]}
    text = "ref AO 0000 x et fakename alpha"
    assert sorted(kinds(text, known=known)) == ["confidential_document_id", "person"]


# resolve and spans


def test_resolve_merges_overlaps():
    d = Detection
    assert resolve([d("amount", 0, 5), d("cin", 3, 8)], FINDING_ORDER) == [d("cin", 0, 8)]
    assert resolve([d("amount", 0, 10), d("email", 2, 4)], FINDING_ORDER) == [d("email", 0, 10)]
    assert resolve([d("bidder_name", 0, 5), d("person_name", 5, 9)], FINDING_ORDER) == [d("person_name", 0, 9)]
    assert resolve([d("amount", 0, 5), d("amount", 6, 9)], FINDING_ORDER) == [d("amount", 0, 5), d("amount", 6, 9)]
    assert resolve([d("amount", 20, 25), d("cin", 0, 4), d("rne", 3, 6)], FINDING_ORDER) == [
        d("cin", 0, 6),
        d("amount", 20, 25),
    ]
    assert resolve([d("reference", 0, 3), d("amount", 2, 6), d("person", 5, 7)], PSEUDONYM_ORDER) == [
        d("person", 0, 7)
    ]
    assert resolve([], FINDING_ORDER) == []


def test_resolve_known_name_inside_email():
    text = "Fakename Alpha.person@example.invalid"
    hits = resolve(detect(text, known=known_bidder("Fakename Alpha")), FINDING_ORDER)
    assert [(d.kind, text[d.start : d.end]) for d in hits] == [("email", text)]


def test_spans_index_the_original_text():
    assert found("㎏ 00000000") == [("cin", "00000000")]
    text = "x​0000​0000​y"
    assert found(text) == [("cin", "0000​0000")]
    text = "ﬁn ００００００００ fin"
    assert found(text) == [("cin", "００００００００")]
    text = "‮J​ean: fake.person@example.invalid"
    assert found(text) == [("email", "fake.person@example.invalid")]
    text = "﷽ Zorglub Testeur"
    assert found(text, known=known_bidder("Zorglub Testeur")) == [("bidder_name", "Zorglub Testeur")]


def test_pattern_kinds_filter():
    text = "00000000 fake.person@example.invalid"
    assert kinds(text, pattern_kinds=frozenset({"email"})) == ["email"]
    assert set(PATTERN_KINDS) == {"cin", "phone", "rne", "email", "amount", "person_name"}


def test_match_budget_raises():
    with pytest.raises(TooComplex):
        detect("a" * 200_000, known=known_bidder("aa"))
    with pytest.raises(TooComplex):
        detect("ab " * 50, known=known_bidder("ab"), max_candidates=10)
    assert kinds("ab " * 5, known=known_bidder("ab"), max_candidates=10) == ["bidder_name"] * 5


def test_worst_case_inputs_are_bounded():
    size = 200_000
    rng = random.Random(0)
    letters = "abcdefghij"
    prefix = "a" * 150
    many_known = {"bidder_name": [prefix + "".join(rng.choice(letters) for _ in range(50)) for _ in range(500)]}
    cases = {
        "no_at": ("a" * size, None),
        "at_only": ("@" * size, None),
        "a_at": ("a@" * (size // 2), None),
        "one_space": ("1 " * (size // 2), None),
        "one_dash": ("1-" * (size // 2), None),
        "digits": ("1" * size, None),
        "honorific": ("M. " * (size // 3), None),
        "honorific_name": ("M. Abc " * (size // 7), None),
        "currency": ("dt " * (size // 3), None),
        "currency_digits": ("1 dt " * (size // 5), None),
        "bracket_at": ("[at]" * (size // 4), None),
        "dots_at": ("a." * 49_999 + "@" + "b." * 50_000, None),
        "arabic": ("ب" * size, None),
        "arabic_honorific": ("السيد " * (size // 6), None),
        "known_prefix": ("".join(rng.choice(letters) for _ in range(size)), many_known),
        "known_prefix_a": ("a" * size, many_known),
        "dense_amounts": ("5 DT " * (size // 5), None),
        "dense_grouped_amounts": ("1,000 DT " * (size // 9), None),
        "dense_grouped_before": ("DT 1,000 " * (size // 9), None),
        "list_comma_space": ("1, " * (size // 3), None),
        "list_comma": ("1," * (size // 2), None),
        "list_pipe": ("1 | " * (size // 4), None),
        "list_semicolon": ("1;" * (size // 2), None),
        "list_arabic_comma": ("1،" * (size // 2), None),
        "list_plus": ("+1, " * (size // 4), None),
        "list_zeros": ("0, " * (size // 3), None),
        "list_years": ("2024, " * (size // 6), None),
        "list_phones": ("25, 555, 777, " * (size // 14), None),
        "list_phones_pipe": ("25 | 555 | 777 x " * (size // 17), None),
        "list_wide_gaps": (("1" + " " * 999 + "," + " " * 999) * (size // 2000), None),
    }
    for name, (text, known) in cases.items():
        assert len(text) <= size
        with bounded(name):
            try:
                detect(text, known=known)
            except TooComplex:
                pass


# grouped amounts


@pytest.mark.parametrize(
    "written",
    [
        "1,000,000 DT",
        "12,500,000.50 DT",
        "1٬000 DT",
        "1'000 TND",
        "1\u2019000 TND",
        "1,000 000 DT",
        "1\u00a0000,5 DT",
        "1\u202f000 DT",
        "1٬000٫50 DT",
        "DT 1,000,000",
        "TND 12,500,000.50",
        "TND 1٬000٫50",
        "DT 1'000",
    ],
)
def test_grouped_amount_is_one_span(written):
    text = f"Offre de {written} au total"
    assert found(text) == [("amount", written)]


def test_comma_followed_by_space_is_a_list_separator():
    # rule: grouping and decimal separators join digits only when written with no space after them
    assert found("1, 2, 3 DT") == [("amount", "3 DT")]
    assert found("DT 1, 2, 3") == [("amount", "DT 1")]
    assert found("lots 4, 5 DT") == [("amount", "5 DT")]


def test_grouped_amount_stops_at_other_text():
    assert found("lot 12, offre 1,000 DT") == [("amount", "1,000 DT")]
    assert found("1,000 DT et 2,000 DT") == [("amount", "1,000 DT"), ("amount", "2,000 DT")]


def test_grouped_amount_scan_is_linear():
    text = "1," * 99_000 + "1 DT"
    with bounded("grouped_amount_scan"):
        result = detect(text)
    assert [d.kind for d in result] == ["amount"]


# invisible fillers and whitespace inside identifiers


@pytest.mark.parametrize("filler", ["\u3164", "\u2800", "\uffa0", "\u115f", "\u1160", "\u17b4", "\u17b5"])
def test_filler_between_digit_groups_is_still_an_identifier(filler):
    text = f"CIN 0000{filler}0000 fin"
    assert found(text) == [("cin", f"0000{filler}0000")]
    assert found(f"0 0{filler}0 0 0 0 0 0") != []


@pytest.mark.parametrize("gap", ["   ", "\t\t\t", "\n", "\r\n", "   \n", " \u00a0 \n", "\n\n", "\r\n\r\n", "  \n\n  "])
def test_whitespace_run_between_digit_groups_is_still_an_identifier(gap):
    assert found(f"x 0000{gap}0000 y") == [("cin", f"0000{gap}0000")]


@pytest.mark.parametrize("gap", ["    ", "\t\t\t\t\t", "\n\n\n", " " * 17, " " * 300, " \u00a0 \u202f\n", "\n    "])
def test_whitespace_run_longer_than_the_bound_ends_a_number(gap):
    assert found(f"x 0000{gap}0000 y") == []


def test_three_versus_four_spaces_between_groups():
    assert found("Tel 25   555   777") == [("phone", "25   555   777")]
    assert found("Tel 25    555   777") == []
    assert found("Tel 25   555    777") == []


def test_per_run_gap_is_bounded_in_original_characters():
    filler = "\u200b"
    assert found("0000-" + filler * 15 + "0000") == [("cin", "0000-" + filler * 15 + "0000")]  # 16 characters
    assert found("0000-" + filler * 16 + "0000") == []  # 17 characters


def test_long_space_gap_is_not_one_finding():
    text = "Tel 25" + " " * 1100 + "555 777"
    assert found(text) == []
    assert all(d.end - d.start <= 128 for d in detect(text))
    left = "Tel 25" + " " * 1100
    right = "555 777"
    for piece in (left, right, left + "\n\n" + right):
        assert "phone" not in kinds(piece)


def test_date_ranges_survive_whitespace_runs():
    assert kinds("2026-01-01    2026-02-02") == []
    assert kinds("2026-01-01\n\n2026-02-02") == []
    assert kinds("2026-01-01 - 2026-02-02") == []
    assert kinds("01/01/2026      02/02/2026") == []


def test_date_glued_to_digits_is_an_identifier():
    assert found("2026-11-2712345678") == [("cin", "2026-11-2712345678")]
    assert found("12345678 2026-11-27") != []


# honorifics


@pytest.mark.parametrize("honorific", sorted(_LATIN_HONORIFICS))
def test_every_latin_honorific_triggers_person_detection(honorific):
    text = f"Contact {honorific.capitalize()}. Fakename Alpha demain"
    assert found(text) == [("person_name", "Fakename Alpha")]


@pytest.mark.parametrize("honorific", sorted(_ARABIC_HONORIFICS))
def test_every_arabic_honorific_triggers_person_detection(honorific):
    text = f"حضر {honorific} فلان الفلاني اليوم"
    assert [k for k, _ in found(text)] == ["person_name"]


@pytest.mark.parametrize("honorific", ["Mlle", "Pr", "Madame", "Mrs", "Me", "Mademoiselle"])
def test_named_latin_honorifics(honorific):
    assert found(f"{honorific} Fakename Alpha") == [("person_name", "Fakename Alpha")]


@pytest.mark.parametrize("honorific", ["الاستاذ", "الانسه"])
def test_named_arabic_honorifics(honorific):
    assert [k for k, _ in found(f"{honorific} فلان")] == ["person_name"]


# currency literals


@pytest.mark.parametrize("literal", ["kdt", "KDT", "millime", "millimes", "دنانير", "مليم", "د.ت", "دينار"])
def test_currency_literals_make_an_amount(literal):
    text = f"prix 500 {literal} net"
    assert found(text) == [("amount", f"500 {literal}")]


# Arabic proclitic before a known value


def test_arabic_al_proclitic_before_known_value():
    text = "مع الفاكنيم اليوم"
    assert found(text, known=known_bidder("فاكنيم")) == [("bidder_name", "فاكنيم")]
    assert found("مع بالفاكنيم", known=known_bidder("فاكنيم")) == [("bidder_name", "فاكنيم")]
    assert found("مع الفاكنيمات", known=known_bidder("فاكنيم")) == []


# normalised length


@pytest.mark.parametrize("char", ["\ufdfa", "\ufdfb"])
def test_nfkc_expanding_input_is_bounded(char):
    text = char * 200_000
    known = known_bidder("Fakename Alpha")
    with bounded(hex(ord(char))):
        try:
            detect(text, known=known)
        except TooComplex:
            pass


def test_normalised_length_over_the_cap_is_too_complex():
    with pytest.raises(TooComplex):
        detect("\ufdfa" * 20_000)
    assert detect("\ufdfa" * 5_000) == []


# phones written across a list of numbers

# Each case: digit groups written with only ASCII digits, and the windows (start, end group index) that are
# phones. A window is a phone exactly when its groups joined by single spaces are a phone for the existing
# classifier; "+" in front of a group is a written plus sign.
EQUIVALENCE_CASES = [
    ("local", ["25", "555", "777"], [(0, 3)]),
    ("leading_group", ["12", "25", "555", "777"], [(1, 4)]),
    ("trailing_group", ["25", "555", "777", "1"], [(0, 3)]),
    ("two_phones", ["25", "555", "777", "26", "555", "777"], [(0, 3), (3, 6)]),
    ("plus_216", ["+216", "25", "555", "777"], [(0, 4)]),
    ("zero_zero_216", ["0", "0", "216", "25", "555", "777"], [(0, 6)]),
    ("double_zero", ["00216", "25", "555", "777"], [(0, 4)]),
    ("tunisian_216", ["216", "25", "555", "777"], [(0, 4)]),
    ("plus_216_years", ["+216", "2024", "2025"], [(0, 3)]),
    ("plus_216_digits", ["+216", "9", "9", "0", "0", "0", "0", "0", "0"], [(0, 9)]),
    ("plus_216_nine_groups", ["+216", "2", "5", "5", "5", "5", "7", "7", "7"], [(0, 9)]),
    ("double_zero_then_zero_two", ["00", "02", "555", "777"], [(0, 4)]),
    ("long_leading_zeros", ["00033", "6", "12", "34", "56", "78"], [(0, 6)]),
    ("ten_groups", ["+33", "6", "1", "2", "3", "4", "5", "6", "7", "8"], [(0, 10)]),
    ("eleven_groups", ["+3", "3", "6", "1", "2", "3", "4", "5", "6", "7", "8"], [(0, 11)]),
    ("zero_row", ["0"] * 12, [(0, 12)]),
    ("year_prefix", ["2024", "2025", "25", "555", "777"], [(2, 5)]),
    ("nine_digits", ["+1234", "56789"], []),
    ("ten_digits", ["+1234", "567890"], [(0, 2)]),
    ("fifteen_digits", ["+12345", "67890", "12345"], [(0, 3)]),
    ("sixteen_digits", ["+1234", "56789", "1234567"], []),
    ("years", ["2024", "2025", "2026"], []),
    ("years_four", ["1999", "2000", "2001", "2002"], []),
    ("quantities", ["10", "200", "300"], []),
    ("mixed_quantities", ["12", "300", "4500"], []),
    ("steps", ["5", "10", "15", "20", "25", "30"], []),
    ("two_groups", ["25", "555"], []),
    ("articles", ["12", "13", "14", "15"], []),
]
LIST_SEPARATORS = [", ", ",", " , ", " | ", "|", "; ", ";", ",   ", ",\n", ",\t"]
ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def _written(groups, separator, arabic=False):
    text = separator.join(groups)
    return text.translate(ARABIC_DIGITS) if arabic else text


def _ascii_content(span):
    """Digits (as ASCII) and plus signs of a finding."""
    return "".join(
        str(unicodedata.decimal(c)) if c.isdecimal() else c for c in span if c.isdecimal() or c == "+"
    )


def _phones(text):
    return [_ascii_content(span) for kind, span in merged(text) if kind == "phone"]


def _expected(groups, windows):
    return ["".join(groups[a:b]) for a, b in windows]


@pytest.mark.parametrize("separator", LIST_SEPARATORS)
@pytest.mark.parametrize("name,groups,windows", EQUIVALENCE_CASES, ids=[c[0] for c in EQUIVALENCE_CASES])
def test_list_form_finds_the_phones_of_the_spaced_form(name, groups, windows, separator):
    assert _phones(_written(groups, separator)) == _expected(groups, windows)


@pytest.mark.parametrize("name,groups,windows", EQUIVALENCE_CASES, ids=[c[0] for c in EQUIVALENCE_CASES])
def test_each_list_window_is_a_phone_exactly_when_its_spaced_form_is(name, groups, windows):
    for a, b in windows:
        spaced = _written(groups[a:b], " ")
        assert merged(spaced) == [("phone", spaced)], (name, spaced)
    if not windows:
        assert _phones(_written(groups, " ")) == []
    if windows == [(0, len(groups))]:
        # the whole case is one phone in the spaced form too: same finding in both forms
        assert _phones(_written(groups, " ")) == _phones(_written(groups, ", ")) == _expected(groups, windows)


@pytest.mark.parametrize("name,groups,windows", EQUIVALENCE_CASES, ids=[c[0] for c in EQUIVALENCE_CASES])
def test_arabic_indic_digits_and_comma_give_the_same_phones(name, groups, windows):
    assert _phones(_written(groups, "، ", arabic=True)) == _expected(groups, windows)
    assert _phones(_written(groups, "،", arabic=True)) == _expected(groups, windows)


@pytest.mark.parametrize(
    "text",
    [
        "25, 555, 777",
        "25,555,777",
        "25 , 555 , 777",
        "25 | 555 | 777",
        "25|555|777",
        "25; 555; 777",
        "25،555،777",
        "25， 555， 777",  # fullwidth comma
        "25,\n555,\n777",
        "25,\t555,\t777",
        "25,   555,   777",
        "25, 555 777",
        "٢٥، ٥٥٥، ٧٧٧",
        "+216, 25, 555, 777",
        "+216 | 25 | 555 | 777",
        "00216, 25, 555, 777",
        "216, 25, 555, 777",
        "+33 | 6 | 12 | 34 | 56 | 78",
        "0, 0, 216, 25, 555, 777",
        "+33 | 6 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8",
    ],
)
def test_list_phone_is_redacted_whatever_the_separator(text):
    assert merged(text) == [("phone", text)]
    assert all(d.end - d.start <= 128 for d in detect(text))


@pytest.mark.parametrize("text", ["25 / 555 / 777", "25/555/777", "25.555.777", "25 - 555 - 777", "25\t555\t777", "25\n555\n777"])
def test_spaced_slash_dot_hyphen_groups_are_phones(text):
    assert found(text) == [("phone", text)]


def test_phone_window_inside_a_longer_list_is_found():
    assert merged("12, 25, 555, 777") == [("phone", "25, 555, 777")]
    assert merged("25, 555, 777, 1") == [("phone", "25, 555, 777")]
    assert merged("25, 555, 777, 26, 555, 777") == [("phone", "25, 555, 777"), ("phone", "26, 555, 777")]
    assert merged("١٢، ٢٥، ٥٥٥، ٧٧٧") == [("phone", "٢٥، ٥٥٥، ٧٧٧")]
    assert merged("٢٥، ٥٥٥، ٧٧٧، ١") == [("phone", "٢٥، ٥٥٥، ٧٧٧")]
    assert merged("٢٥، ٥٥٥، ٧٧٧، ٢٦، ٥٥٥، ٧٧٧") == [("phone", "٢٥، ٥٥٥، ٧٧٧"), ("phone", "٢٦، ٥٥٥، ٧٧٧")]


def test_prefixed_list_length_boundaries():
    assert kinds("+1234, 56789") == []
    assert kinds("00, 33, 61234") == []
    assert merged("+1234, 567890") == [("phone", "+1234, 567890")]
    assert merged("00, 33, 612345") == [("phone", "00, 33, 612345")]
    assert merged("+12345, 67890, 12345") == [("phone", "+12345, 67890, 12345")]
    assert merged("00, 333, 61234, 56789") == [("phone", "00, 333, 61234, 56789")]
    assert "phone" not in kinds("+1234, 56789, 1234567")
    assert "phone" not in kinds("00, 33, 61234, 5678901")


def test_many_group_prefixed_list_is_a_phone():
    for text in ("+216, 2, 5, 5, 5, 5, 7, 7, 7", "+33 | 6 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8"):
        assert merged(text) == [("phone", text)]
        assert [d.start for d in detect(text) if d.kind == "phone"][0] == 0


def test_number_lists_are_not_phones():
    for text in [
        "2024, 2025, 2026",
        "1999 | 2000 | 2001 | 2002",
        "10, 200, 300",
        "12, 300, 4500",
        "5, 10, 15, 20, 25, 30",
        "27/11/2026, 28/11/2026",
        "25, 555",
        "articles 12, 13, 14, 15",
    ]:
        assert kinds(text) == [], text
        assert "phone" not in kinds(text.replace(", ", " ").replace(" | ", " ")), text  # nor in the spaced form


def test_exemptions_apply_per_window():
    assert scanner.redact("0, 0, 0, 0, 0, 0, 25, 555, 777").text == "[PHONE]"  # read as `00` and a number, as when spaced
    assert merged("2024, 2025, 25, 555, 777") == [("phone", "25, 555, 777")]
    assert found("25, 555, 777 DT") == [("amount", "777 DT")]
    assert merged("12, 25, 555, 777, 3 DT") == [("phone", "25, 555, 777"), ("amount", "3 DT")]
    assert merged("27/11/2026, 25, 555, 777") == [("phone", "25, 555, 777")]


def test_two_three_three_list_is_the_accepted_ambiguity():
    """Documented trade-off: a window of 2, 3 and 3 digits is a phone, the same shape as `25 120 300`."""
    assert merged("lots 25, 120, 300") == [("phone", "25, 120, 300")]
    assert merged("25 120 300") == [("phone", "25 120 300")]
    assert merged("25,555,777") == [("phone", "25,555,777")]


def test_list_pass_keeps_per_run_detections():
    assert kinds("25 555 777, 26 555 777") == ["phone", "phone"]
    assert "cin" in kinds("+216, 12345678")
    assert merged("+216, 12345678") == [("cin", "+216, 12345678")]


def test_placeholders_are_inert_in_lists():
    assert kinds("[PHONE], [PHONE] | [CIN]") == []


def test_list_gap_is_bounded():
    assert merged("25,   555, 777") == [("phone", "25,   555, 777")]
    assert merged("25,\n555, 777") == [("phone", "25,\n555, 777")]
    for text in (
        "25,    555, 777",
        "25,\n\n\n555, 777",
        "25,\r\n\r\n\r\n555, 777",
        "25,\t\t\t\t555, 777",
        "25,\n    555, 777",
        "25," + "\u200b" * 20 + "555, 777",
        "25," + " " * 17 + "555, 777",
    ):
        assert "phone" not in kinds(text), repr(text)


def test_list_gap_allows_one_blank_line_like_the_spaced_form():
    # the same gap joins digit groups written with spaces, so the list form must join them too
    for text in ("25,\n\n555, 777", "25 ;\r\n\r\n 555 | 777", "25\n\n555 777", "25,  \n\n  555,\n\n777"):
        assert merged(text) == [("phone", text)], repr(text)
        assert all(d.end - d.start <= 128 for d in detect(text))


def test_list_gap_boundary_is_16_versus_17_original_characters():
    filler = "\u200b"
    ok = "25," + filler * 15 + "555, 777"  # the gap is 16 characters
    assert merged(ok) == [("phone", ok)]
    assert "phone" not in kinds("25," + filler * 16 + "555, 777")  # 17 characters


def _plus_row(gap_chars):
    # `+` and ten single digits: ten digits with a plus is one phone, spanning 11 + 9 gaps characters
    gap = "," + "\u200b" * (gap_chars - 1)
    return "+" + gap.join("1234567890")


def test_list_phone_span_boundary_is_128_versus_129_characters():
    text = _plus_row(13)
    assert len(text) - 9 * 12 == 11 + 9 * 1  # sanity: invisible characters are the only padding
    assert merged(text) == [("phone", text)] and len(text) == 128
    wider = text.replace(",", ",\u200b", 1)
    assert len(wider) == 129
    assert "phone" not in kinds(wider)


def test_list_phone_span_is_bounded():
    assert "phone" not in kinds("25, 555" + " " * 200 + "777")
    for text in ("25, 555, 777", "+33 | 6 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8", _plus_row(13)):
        assert all(d.end - d.start <= 128 for d in detect(text) if d.kind == "phone")


def test_long_gap_list_is_not_one_phone():
    left = "25," + " " * 1100
    right = "555, 777"
    whole = left + "\n\n" + right
    for text in (whole, left, right):
        assert "phone" not in kinds(text)
    assert scanner.redact(whole).text == whole
