"""Nature and IT markers written in arabizi, read by the same fixed lexicons as their French and Arabic twins."""
import pytest

from modules.proc_legal_assistant.nature import detect_it, detect_nature, resolve

WORDS = {
    "works": ["achghal", "ashghal", "a4ghal"],
    "supplies": ["tazwid", "tazwed", "i9tina", "e9tina", "iqtina", "eqtina"],
    "services": ["khadamet", "khadamat", "5adamet", "5adamat"],
    "studies": ["dirasa", "dirasat", "derasa", "drasa", "dirasset", "drasset"],
}
EACH = [(word, nature) for nature, words in WORDS.items() for word in words]


@pytest.mark.parametrize("word, nature", EACH)
def test_each_arabizi_nature(word, nature):
    assert detect_nature(f"chnowa el procedure mta3 {word} b 350 alf dinar") == nature
    assert detect_nature(word) == nature


@pytest.mark.parametrize("question", ["el achghal", "lachghal", "bel achghal", "w achghal", "wachghal", "lel achghal"])
def test_latin_prefixes(question):
    assert detect_nature(question) == "works"


def test_two_natures_stay_unknown():
    assert detect_nature("achghal w tazwid") is None
    assert detect_nature("achghal et dirasa") is None


def test_it_marker():
    result = resolve("tazwid i3lamia")
    assert result.nature == "supplies" and result.category == "it_telecom_studies_and_supplies"
    assert detect_it("dirasa e3lamia") is True and detect_it("tazwid ittisalat") is True


@pytest.mark.parametrize("negation", ["mouch i3lamia", "moch i3lamia", "mech e3lamia", "ghir i3lamiya", "8ir informatique"])
def test_non_it_marker(negation):
    """The negation wins over the bare IT word it contains."""
    assert detect_it(f"tazwid {negation}") is False
    result = resolve(f"tazwid {negation}")
    assert result.category == "other_supplies_and_services"
    assert resolve(f"dirasa {negation}").category == "other_studies"


def test_dirasa_without_marker_is_category_unknown():
    result = resolve("dirasa")
    assert result.nature == "studies" and result.category is None


@pytest.mark.parametrize("word", ["chnowa", "procedure", "mta3", "5edma", "khdamt", "khadmet", "dar", "el", "tazwida",
                                  "achghalou"])
def test_no_false_nature_from_common_words(word):
    assert detect_nature(f"chnowa el {word}" if word != "chnowa" else word) is None


@pytest.mark.parametrize("question, nature", [
    ("un marché de travaux", "works"), ("أشغال بناء", "works"), ("des fournitures", "supplies"),
    ("تزويد بمعدات", "supplies"), ("des services d'entretien", "services"), ("خدمات الحراسة", "services"),
    ("des études", "studies"), ("دراسات", "studies"), ("works", "works"), ("a study", "studies")])
def test_fr_ar_en_natures_unchanged(question, nature):
    assert detect_nature(question) == nature


@pytest.mark.parametrize("question, expected", [
    ("logiciels informatiques", True), ("non informatiques", False), ("hors informatique", False),
    ("software", True), ("إعلامية", True), ("غير إعلامية", False), ("rien", None)])
def test_fr_ar_en_it_unchanged(question, expected):
    assert detect_it(question) is expected
