import pytest

from modules.language.normalize import normalize_arabic


def test_tashkeel_removed():
    assert normalize_arabic("مَرْحَبًا") == "مرحبا"
    assert normalize_arabic("اٰ") == "ا"
    assert normalize_arabic("بٟ") == "ب"


def test_tatweel_removed():
    assert normalize_arabic("مـــرحبا") == "مرحبا"


@pytest.mark.parametrize("src", ["أ", "إ", "آ", "ٱ"])
def test_alef_variants_fold_to_bare_alef(src):
    assert normalize_arabic(f"{src}حمد") == "احمد"


@pytest.mark.parametrize("src", ["ى", "ی"])
def test_alef_maksura_and_farsi_yeh_fold_to_yeh(src):
    assert normalize_arabic(f"على{src}") == "عليي"


def test_teh_marbuta_folds_to_heh():
    assert normalize_arabic("مدرسة") == "مدرسه"


def test_waw_hamza_folds_to_waw():
    assert normalize_arabic("مؤتمر") == "موتمر"


def test_yeh_hamza_folds_to_yeh():
    assert normalize_arabic("رئيس") == "رييس"


def test_keheh_folds_to_kaf():
    assert normalize_arabic("ک") == "ك"


def test_nfkc_applied_first():
    assert normalize_arabic("ﺍ") == "ا"  # presentation form of alef


def test_idempotent():
    for s in ["مَرْحَبًا بِالمَدْرَسَةِ", "أإآٱ ىی ة ؤ ئ ک", "ـ", "abc 123 à", ""]:
        once = normalize_arabic(s)
        assert normalize_arabic(once) == once


def test_latin_and_digits_unchanged():
    s = "Lot7 TEST-A-07 100 TND, café 12/03/2026 ١٢٣"
    assert normalize_arabic(s) == s


def test_empty():
    assert normalize_arabic("") == ""
