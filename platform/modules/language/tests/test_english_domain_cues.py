"""English procurement cue words: short English follow-ups detect as English, other languages unchanged."""

from __future__ import annotations

import pytest

from modules.language import lexicon
from modules.language.detection import detect

NEW_WORDS = "tender tenders deadline deadlines expire expires expiry status risk show meant".split()


@pytest.mark.parametrize(
    "text",
    [
        "No, I meant tender 14",
        "Show the status of tender 12",
        "Which tenders expire this month?",
    ],
)
def test_short_english_follow_up_is_confident_english(text):
    result = detect(text)
    assert result.language == "en"
    assert result.low_confidence is False


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Quels marchés sont à risque ?", "fr"),
        ("Quel est le statut du marché 12 ?", "fr"),
    ],
)
def test_french_is_unchanged(text, language):
    assert detect(text).language == language


def test_new_words_are_english_cues_and_in_no_other_latin_list():
    for word in NEW_WORDS:
        assert word in lexicon.LATN["en"]
        for other in ("fr", "de", "tr", "aeb"):
            assert word not in lexicon.LATN[other]
