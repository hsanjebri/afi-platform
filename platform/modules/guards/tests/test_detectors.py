import random
import time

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


# processor time of the calling thread, so machine load does not decide; HARD_LIMIT_S is the plan's bound
HARD_LIMIT_S = 5
CPU_LIMIT_S = 2


def found(text, **kw):
    return [(d.kind, text[d.start : d.end]) for d in detect(text, **kw)]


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
    }
    for name, (text, known) in cases.items():
        assert len(text) <= size
        began = time.thread_time()
        try:
            detect(text, known=known)
        except TooComplex:
            pass
        cpu = time.thread_time() - began
        assert cpu < CPU_LIMIT_S and cpu < HARD_LIMIT_S, (name, cpu)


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
    began = time.thread_time()
    result = detect(text)
    cpu = time.thread_time() - began
    assert cpu < CPU_LIMIT_S and cpu < HARD_LIMIT_S, cpu
    assert [d.kind for d in result] == ["amount"]


# invisible fillers and whitespace inside identifiers


@pytest.mark.parametrize("filler", ["\u3164", "\u2800", "\uffa0", "\u115f", "\u1160", "\u17b4", "\u17b5"])
def test_filler_between_digit_groups_is_still_an_identifier(filler):
    text = f"CIN 0000{filler}0000 fin"
    assert found(text) == [("cin", f"0000{filler}0000")]
    assert found(f"0 0{filler}0 0 0 0 0 0") != []


@pytest.mark.parametrize("gap", ["    ", "\t\t\t\t\t", "\n", "\r\n\r\n", " " * 300, " \u00a0 \n "])
def test_whitespace_run_between_digit_groups_is_still_an_identifier(gap):
    assert found(f"x 0000{gap}0000 y") == [("cin", f"0000{gap}0000")]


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
    began = time.thread_time()
    try:
        detect(text, known=known)
    except TooComplex:
        pass
    cpu = time.thread_time() - began
    assert cpu < CPU_LIMIT_S and cpu < HARD_LIMIT_S, (hex(ord(char)), cpu)


def test_normalised_length_over_the_cap_is_too_complex():
    with pytest.raises(TooComplex):
        detect("\ufdfa" * 20_000)
    assert detect("\ufdfa" * 5_000) == []
