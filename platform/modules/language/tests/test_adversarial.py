"""Weak evidence must not produce a confident wrong language.

The sentences of `data/adversarial_sentences.jsonl` are French, English, German, Turkish or standard Arabic text
holding names, place names or standard Arabic words that look like dialect cues. A low-confidence answer is
acceptable, a confident correct one too; a confident wrong one is not.
"""
import json
from pathlib import Path

import pytest

from modules.language import detection, lexicon
from modules.language.detection import detect
from modules.language.normalize import normalize_arabic

DATA = Path(__file__).parent / "data" / "adversarial_sentences.jsonl"
ROWS = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines() if line.strip()]

# Words removed from the Arabic lists because they are ordinary standard Arabic (see the comment in lexicon.py).
REMOVED_STANDARD_ARABIC = ["ماشي", "قاع", "نبي", "شن", "زي", "كاين", "كاينه", "اني", "بكره", "زين", "عليا", "فمه",
                           "مالا", "نحب", "تنجم", "بربي"]
# Latin words that are also given names, place-name elements or short function-like strings.
NAME_LIKE = ["ena", "hna", "saha", "elli", "el", "ahla", "barra", "wallah", "ahlen", "inti", "bech", "tawa", "kifah",
             "behi", "fama"]


def test_file_shape_and_size():
    assert {r["source"] for r in ROWS} == {"audit", "implementer"}
    assert sum(r["source"] == "audit" for r in ROWS) == 12
    assert sum(r["source"] == "implementer" for r in ROWS) >= 10
    assert len({r["id"] for r in ROWS}) == len(ROWS)
    for r in ROWS:
        assert set(r) == {"id", "text", "expected_language", "expected_script", "source"}
        assert (r["expected_language"], r["expected_script"]) in {("fr", "Latn"), ("en", "Latn"), ("de", "Latn"),
                                                                   ("tr", "Latn"), ("ar", "Arab")}


@pytest.mark.parametrize("row", ROWS, ids=[r["id"] for r in ROWS])
def test_no_confident_wrong_answer(row):
    found = detect(row["text"], use_model=False)
    wrong = (found.language, found.script) != (row["expected_language"], row["expected_script"])
    assert not (wrong and not found.low_confidence), (row["id"], found)


def test_removed_arabic_words_are_not_cues():
    folded = {normalize_arabic(w) for w in REMOVED_STANDARD_ARABIC}
    for table in lexicon.ARAB.values():
        assert folded.isdisjoint({normalize_arabic(w) for w in table})
    assert detect("ماشي قاع نبي شن زي", use_model=False).language == "ar"


def test_name_like_latin_words_are_weight_one_at_most():
    for word in NAME_LIKE:
        assert lexicon.LATN["aeb"][word] <= 1, word


def test_weight_one_words_alone_never_give_a_confident_dialect():
    for text in ("ena hna saha elli ahla barra wallah el " * 3, "ena hna saha elli ahla barra",
                 "موش ماهوش ماهيش مانيش ماكش ماناش", "كاش ماكاش ماكانش تاعي تاعك تاعنا", "يبي نبو تبو يبو شنهي هني"):
        found = detect(text, use_model=False)
        assert found.confidence <= detection.MIXED_CAP and found.low_confidence, (text, found)


def test_cap_binds_the_model_path_too(monkeypatch):
    from modules.inference import contract as inference

    def decide(request):
        probabilities = {o: (0.99 if o == "aeb" else 0.0025) for o in request.options}
        usage = inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")
        return inference.Decision(task="language.detect", choice="aeb", probabilities=probabilities, usage=usage)

    monkeypatch.setattr(inference, "decide", decide)
    found = detect("Ena Saha est la directrice de la société, elle travaille avec nous.")
    assert found.confidence <= detection.MIXED_CAP and found.low_confidence


def test_firing_needs_a_strong_cue_and_a_combined_score_of_three():
    # one weight-2 cue (score 2) does not switch French off; two weight-2 cues (score 4) do
    one = detect("barcha nous avons besoin du délai pour cette offre merci", use_model=False)
    assert one.language == "fr" and one.low_confidence
    two = detect("barcha 3andi nous avons besoin du délai", use_model=False)
    assert two.language == "aeb" and not two.low_confidence
    # a digit-letter word counts as a strong cue even at weight 1: "3ala" plus weight-1 words reach 3
    digit = detect("3ala ena hna saha", use_model=False)
    assert digit.language == "aeb" and not digit.low_confidence
    # weight-1 words reaching the score of 3 without a strong cue do not fire
    weak = detect("ena hna saha nous avons", use_model=False)
    assert weak.low_confidence
