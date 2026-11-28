from modules.dalila_ontology.normalize import normalize_label


def test_arabic_alef_variants_equal():
    forms = {normalize_label(w) for w in ("أرض", "ارض", "إرض", "آرض")}
    assert len(forms) == 1


def test_tashkeel_stripped():
    assert normalize_label("أَرْض") == normalize_label("أرض")


def test_precomposed_accents_stripped():
    assert normalize_label("Électricité") == "electricite"
    assert normalize_label("ÉLECTRICITÉ") == "electricite"


def test_arabizi_digits_kept_and_case_folded():
    assert normalize_label("9at3a") == "9at3a"
    assert normalize_label("9AT3A") == "9at3a"


def test_punctuation_becomes_space():
    assert normalize_label("l'aéroport") == "l aeroport"


def test_whitespace_collapsed():
    assert normalize_label("  a\t\tb   c ") == "a b c"


def test_empty_results():
    assert normalize_label("") == ""
    assert normalize_label("   ") == ""
    assert normalize_label("'-.") == ""
