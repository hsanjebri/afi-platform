from decimal import Decimal

import pytest

from modules.dalila_widget import phrases


def test_three_languages_have_the_same_template_keys():
    assert set(phrases.TEMPLATES) == {"fr", "ar", "en"}
    keys = set(phrases.TEMPLATES["fr"])
    for language in ("ar", "en"):
        assert set(phrases.TEMPLATES[language]) == keys
    assert set(phrases.PROVISIONAL_PREFIX) == {"fr", "ar", "en"}
    assert set(phrases.INTENT_KEYWORDS) == {"fr", "ar", "en"}


def test_same_placeholders_in_every_language():
    import string

    def fields(text):
        return {f for _, f, _, _ in string.Formatter().parse(text) if f}

    for key, text in phrases.TEMPLATES["fr"].items():
        for language in ("ar", "en"):
            assert fields(phrases.TEMPLATES[language][key]) == fields(text), (key, language)


@pytest.mark.parametrize("value,fr,en", [
    (0, "0", "0"),
    (999, "999", "999"),
    (1000, "1 000", "1,000"),
    (Decimal("1234.5"), "1 234,5", "1,234.5"),
    (1000000, "1 000 000", "1,000,000"),
    (-1234, "-1 234", "-1,234"),
])
def test_format_number(value, fr, en):
    assert phrases.format_number(value, "fr") == fr
    assert phrases.format_number(value, "ar") == fr
    assert phrases.format_number(value, "en") == en


def test_normalize_strips_accents_diacritics_tatweel_and_collapses_spaces():
    assert phrases.normalize("  Zône   ÉLÈVE,  Gabès! ") == "zone eleve gabes"
    assert phrases.normalize("مَنْطِقَةـــ  الصِّنَاعِيَّة") == phrases.normalize("منطقة الصناعية")


def test_keywords_are_normalized():
    assert "pres" in phrases.keywords("proximity")
    assert "aeroport" in phrases.keywords("proximity")
    assert "قطعة" in phrases.keywords("lots")
