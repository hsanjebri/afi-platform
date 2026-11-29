from decimal import Decimal

import pytest

from modules.dalila_study import labels, textline
from modules.dalila_study.labels import (
    CATEGORY_LABELS, KIND_LABELS, LABELS, format_int, format_km, format_score,
)
from modules.dalila_study.tests.pdf_text import extract_text, normalise
from modules.dalila_tools.contract import amenity_kinds, service_categories

ALL_TABLES = {"LABELS": LABELS, "CATEGORY_LABELS": CATEGORY_LABELS, "KIND_LABELS": KIND_LABELS}
SAMPLE = {"n": 12, "code": 345, "lot_id": 67, "rank": 3}


def has_arabic(text: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in text)


def entries():
    return [(f"{table}.{key}", entry) for table, data in ALL_TABLES.items() for key, entry in data.items()]


def test_every_label_has_three_languages():
    for name, entry in entries():
        assert set(entry) == {"fr", "ar", "en"}, name
        assert all(entry[lang].strip() for lang in entry), name
        assert has_arabic(entry["ar"]), name
        assert not has_arabic(entry["fr"]), name
        assert not has_arabic(entry["en"]), name


def test_every_arabic_label_round_trips():
    for name, entry in entries():
        text = entry["ar"].format(**SAMPLE)
        pdf = textline.new_document(rtl=True)
        textline.draw_text(pdf, text, x=10, y=10, width=190, line_height=6, base="rtl", align="right")
        assert normalise(extract_text(bytes(pdf.output()))) == normalise(text), name


def test_every_slug_has_a_label():
    for slug in service_categories():
        assert slug in CATEGORY_LABELS
    assert "other" in CATEGORY_LABELS
    for slug in amenity_kinds().values():
        assert slug in KIND_LABELS


def test_headings_differ_between_languages():
    for key in (k for k in LABELS if k.startswith("section_")):
        assert len({LABELS[key][lang] for lang in ("fr", "ar", "en")}) == 3, key


@pytest.mark.parametrize(
    ("km", "fr", "en"),
    [
        (Decimal("0"), "0,0", "0.0"),
        (Decimal("0.05"), "0,1", "0.1"),
        (Decimal("0.04"), "0,0", "0.0"),
        (Decimal("12.45"), "12,5", "12.5"),
        (Decimal("12.44"), "12,4", "12.4"),
    ],
)
def test_format_km_boundaries(km, fr, en):
    assert format_km(km, "fr") == fr
    assert format_km(km, "en") == en
    assert format_km(km, "ar") == en


def test_format_km_none_is_unknown():
    for lang in ("fr", "ar", "en"):
        assert format_km(None, lang) == LABELS["unknown"][lang]


def test_format_score_rounds_down():
    assert format_score(Decimal("0.9999")) == "0.99"
    assert format_score(Decimal("1")) == "1.00"
    assert format_score(Decimal("0.5")) == "0.50"


def test_format_int_plain_digits():
    assert format_int(3500) == "3500"
    assert labels.format_int(0) == "0"
