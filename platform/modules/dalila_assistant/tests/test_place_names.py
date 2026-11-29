"""The place-name matcher: zone and governorate names typed by a visitor, matched by code against the names the
tools hold, in French, Arabic and Arabizi."""
import pytest

from modules.dalila_assistant import place_names
from modules.dalila_assistant.tests.assistant_helpers import PLACES, FakePlaceNames


@pytest.fixture(autouse=True)
def names(monkeypatch):
    fake = FakePlaceNames()
    monkeypatch.setattr(place_names, "tools", fake)
    place_names.reset()
    yield fake
    place_names.reset()


def kind_and_code(text, arabic_text=None):
    place = place_names.find(text, arabic_text)
    return None if place is None else (place.kind, place.code)


@pytest.mark.parametrize("text", [
    "Quels lots dans la zone de Kasserine ?", "KASSERINE", "kasserine", "des terrains à Kasserine, svp"])
def test_a_governorate_is_matched_whole_word_without_accent_or_case(text):
    assert kind_and_code(text) == ("governorate", 9)


def test_accents_are_ignored_both_ways():
    assert kind_and_code("un terrain à Gabes") == ("governorate", 10)
    assert kind_and_code("un terrain à GABÈS") == ("governorate", 10)


def test_only_whole_words_match():
    assert kind_and_code("la kasserinerie du coin") is None
    assert kind_and_code("bonjour") is None


@pytest.mark.parametrize("text", ["ما هي القطع في القصرين", "قطع بالقصرين", "في ولاية القصرين"])
def test_arabic_is_matched_after_normalisation_with_clitic_prefixes(text):
    assert kind_and_code(text) == ("governorate", 9)


def test_a_zone_is_matched_by_its_own_name_in_french_and_arabic():
    assert kind_and_code("parle-moi de la zone Ghannouch") == ("zone", 71)
    assert kind_and_code("منطقة فريانة") == ("zone", 61)


def test_the_longest_match_wins_and_a_zone_beats_its_governorate(monkeypatch):
    fake = FakePlaceNames({9: ("Kasserine", "القصرين", [(61, "Zone industrielle Kasserine Nord", "منطقة")])})
    place_names.reset()
    monkeypatch.setattr(place_names, "tools", fake)
    assert kind_and_code("la zone industrielle Kasserine Nord") == ("zone", 61)
    assert kind_and_code("la ville de Kasserine") == ("governorate", 9)


def test_a_governorate_carries_its_zones():
    place = place_names.find("Kasserine")
    assert [z.code for z in place.zones] == [61, 62]
    assert place_names.find("Le Kef").zones == ()


@pytest.mark.parametrize("text, arabic", [
    ("chnowa fama fi 9asrine", "شنوا فاما fi 9asrine"),
    ("fama 9at3at fi kasrin", "فاما 9at3at fi kasrin"),
    ("chnowa fama fi el9asrine", "شنوا فاما fi el9asrine"),
])
def test_arabizi_spellings_match_through_the_consonant_skeleton(text, arabic):
    assert kind_and_code(text, arabic) == ("governorate", 9)


def test_arabizi_converted_to_arabic_letters_matches_the_arabic_name():
    assert kind_and_code("fama 9at3at fi 9asrine", "فاما قطع في القصرين") == ("governorate", 9)


def test_the_skeleton_pass_needs_an_arabizi_marker():
    assert kind_and_code("kasrin") is None
    assert kind_and_code("n7eb lot f 9asrine") == ("governorate", 9)


def test_no_data_means_no_match_and_is_not_cached(names):
    names.places = {}
    assert place_names.find("Kasserine") is None
    names.places = dict(PLACES)
    assert kind_and_code("Kasserine") == ("governorate", 9)


def test_data_failure_is_an_empty_index(monkeypatch):
    class Broken:
        def group_lots(self, **_):
            raise RuntimeError("down")
    monkeypatch.setattr(place_names, "tools", Broken())
    place_names.reset()
    assert place_names.find("Kasserine") is None


def test_the_names_are_read_once_per_process(names):
    place_names.find("Kasserine")
    reads = names.reads
    place_names.find("Gabès")
    assert names.reads == reads


def test_a_withheld_zone_name_is_not_matched_and_labelled_by_its_code(monkeypatch):
    fake = FakePlaceNames({9: ("Kasserine", "القصرين", [(61, "Zone 0612345678", None), (62, "Zone Sbeitla", None)])})
    monkeypatch.setattr(place_names, "tools", fake)
    place_names.reset()
    place = place_names.find("Kasserine")
    labels = {z.code: place_names.zone_label(z, "fr") for z in place.zones}
    assert labels[62] == "Zone Sbeitla" and "0612345678" not in labels[61] and "61" in labels[61]
    assert kind_and_code("0612345678") is None


@pytest.mark.parametrize("text, code", [
    ("Quels lots dans la Zone synthétique A ?", 1),
    ("Quels lots dans la zone de Zone synthétique A SYNTH-SENTINEL ?", 1),
    ("Quels lots dans la zone synthétique C", 3),
    ("QUELS LOTS DANS LA ZONE SYNTHETIQUE D ?", 4),
    ("quels lots dans la zone A ?", 1),
    ("lots de la zone C", 3),
    ("lots de la zone 4", 4),
    ("ما هي القطع في منطقة A SYNTH-SENTINEL ؟", 1),
    ("ما هي القطع في منطقة C", 3),
    ("ما هي القطع في المنطقة 3", 3),
    ("ما هي القطع في بمنطقة A", 1),
])
def test_synthetic_zones_by_full_name_short_name_letter_or_code(text, code):
    assert kind_and_code(text) == ("zone", code)


def test_arabizi_zone_word_with_a_letter():
    assert kind_and_code("chnowa fama fi mante9a C", "شنوا فاما fi mante9a C") == ("zone", 3)


def test_a_shared_prefix_is_not_a_zone():
    """« Zone synthétique » alone names three zones: no alias, so the governorate-less text matches nothing."""
    assert place_names.find("lots dans la zone synthétique") is None


def test_a_zone_code_names_a_withheld_zone(monkeypatch):
    fake = FakePlaceNames({9: ("Kasserine", "القصرين", [(61, "Zone 0612345678", None)])})
    monkeypatch.setattr(place_names, "tools", fake)
    place_names.reset()
    assert kind_and_code("lots de la zone 61") == ("zone", 61)
