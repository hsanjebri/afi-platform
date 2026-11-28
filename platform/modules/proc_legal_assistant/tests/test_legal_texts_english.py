from decimal import Decimal

from modules.proc_legal_assistant.notes import NONE_TEXT, NOTES
from modules.proc_legal_assistant.texts import NBSP, TEXTS, fmt_amount

FRENCH_FRAGMENTS = ("DT ", " jours", "toutes taxes", "à confirmer", "marché", "commission de")


def test_every_note_has_english():
    for note in NOTES:
        assert note.text.get("en", "").strip(), note.id
        assert set(note.text) == {"fr", "ar", "en"}, note.id
    assert NONE_TEXT["en"].strip()
    assert set(NONE_TEXT) == {"fr", "ar", "en"}


def test_fmt_amount_english():
    cases = {"999": "999", "1000": "1,000", "350000": "350,000", "350000.500": "350,000.500", "0.500": "0.500",
             "1234567": "1,234,567"}
    for raw, expected in cases.items():
        assert fmt_amount(Decimal(raw), "en") == expected, raw
    assert fmt_amount(Decimal("350000.000"), "en") == "350,000"
    assert fmt_amount(Decimal("-1000.5"), "en") == "-1,000.500"


def test_fmt_amount_french_and_arabic_unchanged():
    assert fmt_amount(Decimal("999")) == "999"
    assert fmt_amount(Decimal("1000")) == f"1{NBSP}000"
    assert fmt_amount(Decimal("350000")) == f"350{NBSP}000"
    assert fmt_amount(Decimal("350000.500")) == f"350{NBSP}000,500"
    assert fmt_amount(Decimal("0.500"), "ar") == "0,500"


def test_english_texts_hold_no_french_word():
    for key, by_lang in TEXTS.items():
        for fragment in FRENCH_FRAGMENTS:
            assert fragment not in by_lang["en"], (key, fragment)
    for note in NOTES:
        for fragment in FRENCH_FRAGMENTS:
            assert fragment not in note.text["en"], (note.id, fragment)
