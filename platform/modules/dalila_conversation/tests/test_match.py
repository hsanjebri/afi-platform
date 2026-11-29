"""match.read_slots / match_place: places read inside a sentence, exactly (addendum to #32)."""
import re
from pathlib import Path

import pytest

from modules.dalila_conversation import match
from modules.dalila_conversation.contract import ChoiceOption
from modules.dalila_learning.contract import ConceptRef


def opt(key: str, fr: str, ar: str) -> ChoiceOption:
    value = None if key == "zone:any" else int(key.split(":")[1])
    return ChoiceOption(key=key, labels={"fr": fr, "ar": ar, "en": fr, "de": fr, "tr": fr}, value=value)


GOVERNORATES = [
    opt("governorate:31", "Kasbaline", "القصبالين"),
    opt("governorate:32", "Ain Hamra", "عين الحمراء"),
    opt("governorate:33", "Kasbaline Nord", "القصبالين الشمالية"),
    opt("governorate:35", "Le Morne", "المرن"),
]
ZONES = [
    opt("zone:301", "Zone du Lac", "منطقة البحيرة"),
    opt("zone:302", "Zone du Lac 2", "منطقة البحيرة 2"),
    opt("zone:303", "Kasbaline", "القصبالين"),
    opt("zone:304", "Medina", "المدينة"),
    opt("zone:305", "MÉDINA", "المدينة"),
    opt("zone:any", "Toutes les zones", "كل المناطق"),
]
RESTART = ChoiceOption(key="restart:0", labels={k: "Recommencer" for k in ("fr", "ar", "en", "de", "tr")}, value=None)


def zones_of(_code: int):
    return ZONES


def read(text, step="governorate", offered=None, synonyms=None, zones=zones_of):
    offered = offered if offered is not None else (GOVERNORATES if step == "governorate" else ZONES)
    return match.read_slots(text, step=step, offered=offered, zones_of=zones, synonyms=lambda: synonyms or {})


def keys(reading):
    return (reading.governorate and reading.governorate.key, reading.zone and reading.zone.key)


@pytest.mark.parametrize("text", ["Kasbaline", "KASBALINE", "Kasbalîne", "kasbaline?"])
def test_exact_label_case_accents_punctuation(text):
    assert keys(read(text)) == ("governorate:31", None)


@pytest.mark.parametrize("text", ["القصبالين", "قصبالين", "بالقصبالين", "في القصبالين", "للقصبالين", "والقصبالين"])
def test_arabic_article_and_proclitics(text):
    assert read(text).governorate.key == "governorate:31"


def test_harakat_inside_word():
    assert read("القَصبالين").governorate.key == "governorate:31"


def test_arabizi_digits():
    assert read("9asbaline").governorate.key == "governorate:31"
    assert read("3in 7amra").governorate.key == "governorate:32"
    assert not read("7").found


def test_arabizi_digit_only_inside_letters():
    assert not read("9 asbaline").found


@pytest.mark.parametrize("text", ["kasbalin", "kasbalyne"])
def test_near_spelling_is_a_miss(text):
    assert not read(text).found


@pytest.mark.parametrize("text", ["kasba", "ain", "hamra", "morne"])
def test_partial_name_does_not_match(text):
    assert not read(text).found
    assert read("le morne").governorate.key == "governorate:35"


def test_extra_words():
    assert read("je cherche un terrain à Kasbaline svp").governorate.key == "governorate:31"


def test_two_names_are_ambiguous():
    reading = read("Kasbaline ou Ain Hamra")
    assert [o.key for o in reading.ambiguous] == ["governorate:31", "governorate:32"]
    assert reading.governorate is None


@pytest.mark.parametrize("text", ["Kasbaline Nord ou Kasbaline", "Kasbaline ou Kasbaline Nord"])
def test_separately_named_shorter_place_is_ambiguous(text):
    assert [o.key for o in read(text).ambiguous] == ["governorate:31", "governorate:33"]


def test_longer_name_wins_by_containment():
    assert read("kasbaline nord").governorate.key == "governorate:33"


def test_same_name_twice_is_ambiguous():
    assert [o.key for o in read("medina", step="zone").ambiguous] == ["zone:304", "zone:305"]


def test_label_digits_must_be_equal():
    assert read("zone du lac 2", step="zone").zone.key == "zone:302"
    assert read("zone du lac 3", step="zone").zone.key == "zone:301"


def test_any_zone_and_restart_never_matched():
    assert not read("toutes les zones", step="zone").found
    assert not read("recommencer", step="zone", offered=[*ZONES, RESTART]).found
    assert not read("كل المناطق", step="zone").found


def test_label_beats_synonym():
    reading = read("kasbaline", synonyms={"kasbaline": ConceptRef(kind="governorate", code=32)})
    assert reading.governorate.key == "governorate:31"


def test_synonym_in_a_sentence():
    reading = read("je veux qayrawan svp", synonyms={"qayrawan": ConceptRef(kind="governorate", code=31)})
    assert reading.governorate.key == "governorate:31"


def test_synonym_of_unoffered_code_ignored():
    assert not read("qayrawan", synonyms={"qayrawan": ConceptRef(kind="governorate", code=99)}).found


def test_synonyms_failure_is_empty():
    def boom():
        raise RuntimeError("down")
    reading = match.read_slots("qayrawan", step="governorate", offered=GOVERNORATES, zones_of=zones_of, synonyms=boom)
    assert not reading.found
    assert read("Kasbaline").governorate.key == "governorate:31"


def test_governorate_words_are_not_a_zone():
    reading = read("n7eb 5000 m2 f Kasbaline")
    assert keys(reading) == ("governorate:31", None)
    assert reading.area == 5000


def test_full_sentence_slots():
    reading = read("je cherche 5000 m2 à Kasbaline zone du lac")
    assert keys(reading) == ("governorate:31", "zone:301")
    assert reading.area == 5000


def test_zone_digit_not_grouped_into_area():
    assert (lambda r: (r.zone.key, r.area))(read("zone du lac 2 500 m2", step="zone")) == ("zone:302", 500)
    assert (lambda r: (r.zone.key, r.area))(read("zone du lac 2 5000", step="zone")) == ("zone:302", 5000)
    without = [z for z in ZONES if z.key != "zone:302"]
    reading = read("zone du lac 2 500 m2", step="zone", offered=without)
    assert (reading.zone.key, reading.area) == ("zone:301", 2500)


def test_cued_area_alone():
    reading = read("5000 m2")
    assert (reading.found, reading.area, keys(reading)) == (True, 5000, (None, None))


def test_uncued_alone_is_nothing():
    assert not read("5000").found
    assert not read("Kairwan 2026").found


def test_uncued_next_to_place():
    reading = read("Kasbaline 5000")
    assert (reading.governorate.key, reading.area) == ("governorate:31", 5000)
    reading = read("zone du lac 3", step="zone")
    assert (reading.zone.key, reading.area) == ("zone:301", 3)


def test_unit_word_makes_area_unclear():
    reading = read("5 hectares à Kasbaline zone du lac")
    assert keys(reading) == ("governorate:31", "zone:301")
    assert reading.area is None and reading.area_unclear


def test_area_out_of_range_with_place():
    reading = read("50 000 000 m2 à Kasbaline")
    assert reading.governorate.key == "governorate:31"
    assert reading.area is None and reading.area_unclear


def test_zone_step_reads_zones_only():
    assert not read("Ain Hamra", step="zone").found
    assert read("Kasbaline", step="zone").zone.key == "zone:303"


def test_ambiguous_governorate_reads_no_zone():
    reading = read("Kasbaline ou Ain Hamra zone du lac 5000")
    assert [o.key for o in reading.ambiguous] == ["governorate:31", "governorate:32"]
    assert reading.zone is None and reading.governorate is None
    assert reading.area == 5000


def test_ambiguous_zone_keeps_governorate():
    reading = read("Kasbaline medina 400 m2")
    assert reading.governorate.key == "governorate:31"
    assert [o.key for o in reading.ambiguous] == ["zone:304", "zone:305"]
    assert reading.area == 400


def test_zones_failure_keeps_governorate():
    def boom(_code):
        raise RuntimeError("down")
    assert read("Kasbaline zone du lac", zones=boom).governorate.key == "governorate:31"


def test_nothing_found():
    assert not read("bonjour").found
    assert not read("?!").found


def test_no_detection_no_similarity():
    source = Path(match.__file__).read_text(encoding="utf-8")
    for word in ("inference", "agent", "difflib", "detect", "arabizi_to_arabic", "embedding", "modules.language"):
        assert not re.search(word, source, re.IGNORECASE), word
